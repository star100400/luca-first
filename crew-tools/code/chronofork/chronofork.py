#!/usr/bin/env python3
"""chronofork.py — 루루 크루 크로노포크 (실행 스팬 기록 · 포크 · 산출물 비교).

다단계 스크립트/파이프라인 실행을 단계별 스팬(span)으로 기록하고,
과거 스팬 지점에서 분기(fork)해 이후 단계만 재실행하며,
원본 실행과 포크 실행의 산출물을 해시/diff로 비교한다.

핵심 개념:
  - 스팬(span): 파이프라인의 한 단계 실행 기록.
    {span_id, step_id, index, started_at, ended_at, duration_s,
     command, inputs(해시 포함), outputs, exit_code, status,
     side_effect, snapshot{dir, manifest, manifest_hash}}
  - 스냅샷: 각 스팬 종료 시점의 작업 디렉터리 복사본 + 파일 해시 목록(manifest).
  - 포크: 지정 스팬의 스냅샷으로 작업 디렉터리를 복원한 뒤 이후 단계만 재실행.
    원본 실행 기록은 전혀 건드리지 않는다. side_effect 스팬은 재실행에서
    제외되고 status=skipped_side_effect 로 기록되며 비교 리포트에 명시된다.
  - 비교: 두 실행의 스팬별 스냅샷 해시와 최종 산출물을 비교해
    added/removed/modified/unchanged + 텍스트 unified diff 리포트를 낸다.

파이프라인 정의 (JSON):
  {
    "name": "demo",
    "steps": [
      {"id": "prepare", "name": "준비",
       "command": ["python3", "-c", "open('input.txt','w').write('hi\\n')"],
       "inputs": [], "outputs": ["input.txt"], "side_effect": false},
      {"id": "notify", "command": "curl -s https://example.com/hook",
       "side_effect": true}
    ]
  }
  - command: 문자열이면 셸로 실행, 리스트면 셸 없이 실행.
  - inputs/outputs: 작업 디렉터리 기준 상대 경로. inputs는 실행 전 해시를,
    outputs는 실행 후 존재 여부·해시를 기록한다. 선언하지 않은 변경 파일도
    스냅샷 diff로 discovered_outputs에 기록된다.
  - env: 단계별 추가 환경 변수 (선택).
  - side_effect: true면 네트워크 호출·외부 전송 등 외부 부작용이 있는 단계로
    표시되어 포크 재실행에서 제외된다.

사용 예:
  python3 chronofork.py run --pipeline pipeline.json --workdir ./work --store ./store
  python3 chronofork.py fork --store ./store --run <RUN_ID> --from-span s002-transform \\
      --workdir ./work-fork --pipeline pipeline_v2.json
  python3 chronofork.py compare --store ./store --a <RUN_ID> --b <FORK_ID> --report compare.md
  python3 chronofork.py list --store ./store
  python3 chronofork.py show --store ./store --run <RUN_ID>
"""
import argparse
import difflib
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

TOOL = "chronofork.py"
VERSION = "1.0.0"
IGNORE_NAMES = {"__pycache__", ".chronofork"}
TEXT_DIFF_MAX_BYTES = 65536
TEXT_DIFF_MAX_LINES = 40


# --------------------------------------------------------------------------- #
# 기본 유틸
# --------------------------------------------------------------------------- #
def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def hash_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest_hash(manifest: list) -> str:
    h = hashlib.sha256()
    for e in sorted(manifest, key=lambda x: x["path"]):
        h.update(f"{e['path']}:{e['sha256']}:{e['size']}\n".encode("utf-8"))
    return h.hexdigest()


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def iter_workdir_files(workdir: Path, store: Path | None = None):
    """작업 디렉터리 파일 목록 (스토어·캐시 제외). 상대 경로 정렬 반환."""
    workdir = workdir.resolve()
    store_r = store.resolve() if store else None
    out = []
    for p in sorted(workdir.rglob("*")):
        if any(part in IGNORE_NAMES for part in p.relative_to(workdir).parts):
            continue
        if store_r is not None and _is_within(p, store_r):
            continue
        if p.is_file():
            out.append(p)
    return out


def build_manifest(workdir: Path, store: Path | None = None) -> list:
    workdir = workdir.resolve()
    manifest = []
    for p in iter_workdir_files(workdir, store):
        manifest.append({
            "path": str(p.relative_to(workdir)),
            "sha256": hash_file(p),
            "size": p.stat().st_size,
        })
    return manifest


def diff_manifests(before: list, after: list) -> dict:
    b = {e["path"]: e for e in before}
    a = {e["path"]: e for e in after}
    return {
        "added": sorted(set(a) - set(b)),
        "removed": sorted(set(b) - set(a)),
        "modified": sorted(p for p in set(a) & set(b)
                           if a[p]["sha256"] != b[p]["sha256"]),
        "unchanged": sorted(p for p in set(a) & set(b)
                            if a[p]["sha256"] == b[p]["sha256"]),
    }


# --------------------------------------------------------------------------- #
# 스냅샷
# --------------------------------------------------------------------------- #
def snapshot_workdir(workdir: Path, snap_dir: Path, store: Path | None = None) -> dict:
    """작업 디렉터리를 snap_dir/files 로 복사하고 해시 manifest를 만든다."""
    workdir = workdir.resolve()
    files_dir = snap_dir / "files"
    if files_dir.exists():
        shutil.rmtree(files_dir)
    files_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for p in iter_workdir_files(workdir, store):
        rel = p.relative_to(workdir)
        dst = files_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        manifest.append({"path": str(rel), "sha256": hash_file(dst),
                         "size": dst.stat().st_size})
    snap = {"dir": str(snap_dir), "files_dir": str(files_dir),
            "manifest": manifest, "manifest_hash": manifest_hash(manifest),
            "file_count": len(manifest)}
    (snap_dir / "manifest.json").write_text(
        json.dumps(snap, ensure_ascii=False, indent=2), encoding="utf-8")
    return snap


def restore_snapshot(snap_dir: Path, workdir: Path, store: Path | None = None) -> dict:
    """스냅샷으로 작업 디렉터리를 복원한다. 스토어가 작업 디렉터리 안에 있으면 보존."""
    snap_dir = snap_dir.resolve()
    workdir = workdir.resolve()
    files_dir = snap_dir / "files"
    if not files_dir.is_dir():
        raise FileNotFoundError(f"스냅샷 파일 디렉터리가 없음: {files_dir}")
    workdir.mkdir(parents=True, exist_ok=True)
    store_r = store.resolve() if store else None
    # 기존 내용 제거 (스토어 보존)
    for child in list(workdir.iterdir()):
        if store_r is not None and _is_within(child, store_r):
            continue
        if child.name in IGNORE_NAMES and store_r is None:
            # 스토어가 밖에 있어도 .chronofork 캐시는 남기지 않는다
            if child.name == ".chronofork":
                shutil.rmtree(child, ignore_errors=True)
                continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    restored = []
    for p in sorted(files_dir.rglob("*")):
        if p.is_file():
            rel = p.relative_to(files_dir)
            dst = workdir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dst)
            restored.append(str(rel))
    manifest = build_manifest(workdir, store)
    return {"restored_files": restored, "manifest": manifest,
            "manifest_hash": manifest_hash(manifest)}


def try_git_worktree(workdir: Path, target: Path) -> dict:
    """git worktree 활용 시도. 실패하면 사유를 반환하고 호출자가 스냅샷 복원으로 폴백한다."""
    git_dir = workdir / ".git"
    if not git_dir.exists():
        return {"ok": False, "reason": "작업 디렉터리가 git 저장소가 아님"}
    try:
        p = subprocess.run(["git", "-C", str(workdir), "worktree", "add",
                            "--detach", str(target), "HEAD"],
                           capture_output=True, text=True, timeout=60)
        if p.returncode != 0:
            return {"ok": False, "reason": f"git worktree 실패: {p.stderr.strip()[-300:]}"}
        return {"ok": True, "path": str(target)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"{type(e).__name__}: {e}"}


# --------------------------------------------------------------------------- #
# 파이프라인 실행
# --------------------------------------------------------------------------- #
def load_pipeline(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("파이프라인에 steps가 비어 있음")
    ids = [s.get("id") for s in steps]
    if any(not i for i in ids):
        raise ValueError("모든 단계에 id가 필요함")
    if len(set(ids)) != len(ids):
        raise ValueError(f"단계 id 중복: {ids}")
    for s in steps:
        if "command" not in s:
            raise ValueError(f"단계 {s['id']}에 command가 없음")
    return data


def describe_inputs(workdir: Path, inputs: list) -> list:
    out = []
    for rel in inputs or []:
        p = workdir / rel
        entry = {"path": rel, "exists": p.is_file(), "sha256": None, "size": None}
        if entry["exists"]:
            entry["sha256"] = hash_file(p)
            entry["size"] = p.stat().st_size
        out.append(entry)
    return out


def describe_outputs(workdir: Path, outputs: list) -> list:
    return describe_inputs(workdir, outputs)


def execute_step(step: dict, workdir: Path, timeout: float) -> dict:
    cmd = step["command"]
    env = dict(os.environ)
    env.update({k: str(v) for k, v in (step.get("env") or {}).items()})
    t0 = time.time()
    started_epoch = t0
    started_at = now_iso()
    result = {"exit_code": None, "stdout_tail": "", "stderr_tail": "",
              "error": None, "timed_out": False}
    try:
        if isinstance(cmd, str):
            p = subprocess.run(cmd, shell=True, capture_output=True, text=True,
                               timeout=timeout, cwd=str(workdir), env=env)
            cmd_repr = cmd
        else:
            p = subprocess.run([str(c) for c in cmd], capture_output=True,
                               text=True, timeout=timeout, cwd=str(workdir), env=env)
            cmd_repr = " ".join(shlex.quote(str(c)) for c in cmd)
        result["exit_code"] = p.returncode
        result["stdout_tail"] = p.stdout[-2000:]
        result["stderr_tail"] = p.stderr[-2000:]
    except subprocess.TimeoutExpired as e:
        result["timed_out"] = True
        result["error"] = f"타임아웃 {timeout}s 초과"
        result["stdout_tail"] = (e.stdout or "")[-2000:] if isinstance(e.stdout, str) else ""
        result["stderr_tail"] = (e.stderr or "")[-2000:] if isinstance(e.stderr, str) else ""
        cmd_repr = cmd if isinstance(cmd, str) else " ".join(shlex.quote(str(c)) for c in cmd)
    except Exception as e:  # noqa: BLE001
        result["error"] = f"{type(e).__name__}: {e}"
        cmd_repr = cmd if isinstance(cmd, str) else " ".join(shlex.quote(str(c)) for c in cmd)
    ended_epoch = time.time()
    result.update({"command_repr": cmd_repr, "started_at": started_at,
                   "ended_at": now_iso(), "started_epoch": started_epoch,
                   "ended_epoch": ended_epoch,
                   "duration_s": round(ended_epoch - started_epoch, 3)})
    return result


def make_run_id(prefix: str = "run") -> str:
    return f"{prefix}-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"


def run_dir_of(store: Path, run_id: str) -> Path:
    return store / "runs" / run_id


def save_run(store: Path, run: dict) -> Path:
    rd = run_dir_of(store, run["run_id"])
    rd.mkdir(parents=True, exist_ok=True)
    path = rd / "run.json"
    tmp = rd / "run.json.tmp"
    tmp.write_text(json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def load_run(store: Path, run_id: str) -> dict:
    path = run_dir_of(store, run_id) / "run.json"
    if not path.is_file():
        raise FileNotFoundError(f"실행 기록이 없음: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _execute_steps(*, pipeline: dict, steps_with_index: list, workdir: Path,
                   store: Path, run: dict, timeout: float,
                   stop_on_failure: bool, skip_side_effect: bool) -> dict:
    """steps_with_index: [(global_index, step), ...] 를 실행해 run['spans']에 추가."""
    workdir.mkdir(parents=True, exist_ok=True)
    run_dir = run_dir_of(store, run["run_id"])
    overall_ok = True
    for idx, step in steps_with_index:
        step_id = step["id"]
        span_id = f"s{idx + 1:03d}-{step_id}"
        side_effect = bool(step.get("side_effect", False))
        before_manifest = build_manifest(workdir, store)
        inputs_desc = describe_inputs(workdir, step.get("inputs") or [])
        snap_dir = run_dir / "snapshots" / span_id

        if skip_side_effect and side_effect:
            # 포크 재실행: 외부 부작용 스팬은 실행하지 않는다.
            t = now_iso()
            epoch = time.time()
            snap = snapshot_workdir(workdir, snap_dir, store)
            span = {
                "span_id": span_id, "step_id": step_id, "index": idx,
                "name": step.get("name", step_id),
                "command": step["command"], "command_repr": (
                    step["command"] if isinstance(step["command"], str)
                    else " ".join(shlex.quote(str(c)) for c in step["command"])),
                "inputs": inputs_desc,
                "outputs": describe_outputs(workdir, step.get("outputs") or []),
                "discovered_outputs": {"added": [], "removed": [], "modified": []},
                "started_at": t, "ended_at": t, "started_epoch": epoch,
                "ended_epoch": epoch, "duration_s": 0.0,
                "exit_code": None, "status": "skipped_side_effect",
                "side_effect": True, "inherited": False,
                "stdout_tail": "", "stderr_tail": "",
                "note": "외부 부작용(side_effect) 스팬이라 포크 재실행에서 제외됨",
                "snapshot": snap,
            }
            run["spans"].append(span)
            save_run(store, run)
            continue

        exec_r = execute_step(step, workdir, timeout)
        snap = snapshot_workdir(workdir, snap_dir, store)
        discovered = diff_manifests(before_manifest, snap["manifest"])
        exit_code = exec_r["exit_code"]
        ok = (exit_code == 0) and not exec_r["timed_out"] and exec_r["error"] is None
        span = {
            "span_id": span_id, "step_id": step_id, "index": idx,
            "name": step.get("name", step_id),
            "command": step["command"], "command_repr": exec_r["command_repr"],
            "inputs": inputs_desc,
            "outputs": describe_outputs(workdir, step.get("outputs") or []),
            "discovered_outputs": {k: discovered[k] for k in ("added", "removed", "modified")},
            "started_at": exec_r["started_at"], "ended_at": exec_r["ended_at"],
            "started_epoch": exec_r["started_epoch"], "ended_epoch": exec_r["ended_epoch"],
            "duration_s": exec_r["duration_s"],
            "exit_code": exit_code,
            "status": "ok" if ok else "failed",
            "side_effect": side_effect, "inherited": False,
            "stdout_tail": exec_r["stdout_tail"], "stderr_tail": exec_r["stderr_tail"],
            "error": exec_r["error"],
            "snapshot": snap,
        }
        run["spans"].append(span)
        save_run(store, run)
        if not ok:
            overall_ok = False
            if stop_on_failure:
                break
    return {"ok": overall_ok}


def run_pipeline(pipeline: dict, workdir: Path, store: Path,
                 run_id: str | None = None, timeout: float = 120.0,
                 stop_on_failure: bool = True) -> dict:
    workdir = workdir.resolve()
    store = store.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    store.mkdir(parents=True, exist_ok=True)
    run_id = run_id or make_run_id("run")
    run = {
        "tool": TOOL, "version": VERSION, "run_id": run_id,
        "kind": "original", "parent_run_id": None, "fork_from_span": None,
        "pipeline_name": pipeline.get("name", ""),
        "pipeline": pipeline,
        "workdir": str(workdir), "store": str(store),
        "created_at": now_iso(), "status": "running", "spans": [],
    }
    save_run(store, run)
    r = _execute_steps(pipeline=pipeline,
                       steps_with_index=list(enumerate(pipeline["steps"])),
                       workdir=workdir, store=store, run=run, timeout=timeout,
                       stop_on_failure=stop_on_failure, skip_side_effect=False)
    run["status"] = "ok" if r["ok"] else "failed"
    run["finished_at"] = now_iso()
    save_run(store, run)
    return run


# --------------------------------------------------------------------------- #
# 포크
# --------------------------------------------------------------------------- #
def find_span(run: dict, span_ref: str) -> tuple:
    """span_id 또는 step_id 로 스팬을 찾는다. (index_in_spans, span) 반환."""
    for i, s in enumerate(run["spans"]):
        if s["span_id"] == span_ref or s["step_id"] == span_ref:
            return i, s
    raise ValueError(f"스팬을 찾을 수 없음: {span_ref} "
                     f"(가능: {[s['span_id'] for s in run['spans']]})")


def fork_run(store: Path, orig_run_id: str, from_span: str,
             workdir: Path | None = None, pipeline_override: dict | None = None,
             run_id: str | None = None, timeout: float = 120.0,
             include_span: bool = False, use_git_worktree: bool = False,
             stop_on_failure: bool = True) -> dict:
    store = store.resolve()
    orig = load_run(store, orig_run_id)
    span_pos, fork_span = find_span(orig, from_span)
    fork_index = fork_span["index"]  # 파이프라인 단계 인덱스
    pipeline = pipeline_override or orig["pipeline"]

    # 재실행 대상: 포크 스팬 이후 단계 (include_span이면 그 단계부터)
    start_idx = fork_index if include_span else fork_index + 1
    steps_to_run = [(i, s) for i, s in enumerate(pipeline["steps"]) if i >= start_idx]
    if not steps_to_run:
        raise ValueError("재실행할 이후 단계가 없음 (마지막 스팬에서 포크함)")

    run_id = run_id or make_run_id("fork")
    if workdir is None:
        orig_wd = Path(orig["workdir"])
        workdir = orig_wd.parent / f"{orig_wd.name}-fork-{run_id}"
    workdir = workdir.resolve()

    # 복원: include_span이면 포크 스팬 "이전" 상태가 필요하므로 직전 스팬 스냅샷 사용.
    restore_info = {}
    git_info = None
    if use_git_worktree:
        git_info = try_git_worktree(Path(orig["workdir"]), workdir)
    if include_span:
        if span_pos == 0:
            # 첫 단계부터 재실행: 빈 작업 디렉터리에서 시작 (원본 시작 상태와 동일 가정)
            workdir.mkdir(parents=True, exist_ok=True)
            for child in list(workdir.iterdir()):
                if _is_within(child, store):
                    continue
                shutil.rmtree(child) if child.is_dir() else child.unlink()
            restore_info = {"restored_from": None,
                            "note": "첫 스팬부터 재실행이라 빈 작업 디렉터리에서 시작",
                            "restored_files": []}
            prefix_spans = []
        else:
            prev_span = orig["spans"][span_pos - 1]
            restore_info = restore_snapshot(Path(prev_span["snapshot"]["dir"]),
                                            workdir, store)
            restore_info["restored_from"] = prev_span["span_id"]
            prefix_spans = orig["spans"][:span_pos]
    else:
        restore_info = restore_snapshot(Path(fork_span["snapshot"]["dir"]),
                                        workdir, store)
        restore_info["restored_from"] = fork_span["span_id"]
        prefix_spans = orig["spans"][:span_pos + 1]

    # 복원 무결성: 복원 직후 manifest가 원본 스냅샷 manifest와 같은지 기록
    expected_hash = None
    if restore_info.get("restored_from"):
        src = next(s for s in orig["spans"]
                   if s["span_id"] == restore_info["restored_from"])
        expected_hash = src["snapshot"]["manifest_hash"]
    restore_info["expected_manifest_hash"] = expected_hash
    restore_info["restore_ok"] = (
        expected_hash is None
        or restore_info.get("manifest_hash") == expected_hash)

    inherited = []
    for s in prefix_spans:
        c = dict(s)
        c["inherited"] = True
        c["inherited_from_run"] = orig_run_id
        inherited.append(c)

    run = {
        "tool": TOOL, "version": VERSION, "run_id": run_id,
        "kind": "fork", "parent_run_id": orig_run_id,
        "fork_from_span": fork_span["span_id"], "fork_from_step": fork_span["step_id"],
        "include_span": include_span,
        "pipeline_name": pipeline.get("name", orig.get("pipeline_name", "")),
        "pipeline": pipeline,
        "workdir": str(workdir), "store": str(store),
        "created_at": now_iso(), "status": "running",
        "restore": restore_info, "git_worktree": git_info,
        "spans": inherited,
    }
    save_run(store, run)
    r = _execute_steps(pipeline=pipeline, steps_with_index=steps_to_run,
                       workdir=workdir, store=store, run=run, timeout=timeout,
                       stop_on_failure=stop_on_failure, skip_side_effect=True)
    run["status"] = "ok" if r["ok"] else "failed"
    run["finished_at"] = now_iso()
    skipped = [s["span_id"] for s in run["spans"]
               if s["status"] == "skipped_side_effect"]
    run["skipped_side_effect_spans"] = skipped
    save_run(store, run)
    return run


# --------------------------------------------------------------------------- #
# 비교
# --------------------------------------------------------------------------- #
def _read_snapshot_text(snap_dir: str, rel: str):
    p = Path(snap_dir) / "files" / rel
    if not p.is_file() or p.stat().st_size > TEXT_DIFF_MAX_BYTES:
        return None
    try:
        return p.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def text_diff(a_text: str, b_text: str, rel: str) -> str:
    diff = list(difflib.unified_diff(
        a_text.splitlines(keepends=True), b_text.splitlines(keepends=True),
        fromfile=f"a/{rel}", tofile=f"b/{rel}"))
    if len(diff) > TEXT_DIFF_MAX_LINES:
        diff = diff[:TEXT_DIFF_MAX_LINES] + [f"... (diff {len(diff)}줄 중 앞부분만 표시)\n"]
    return "".join(diff)


def compare_runs(store: Path, run_a_id: str, run_b_id: str) -> dict:
    store = store.resolve()
    a = load_run(store, run_a_id)
    b = load_run(store, run_b_id)

    def by_step(run):
        m = {}
        for s in run["spans"]:
            m[s["step_id"]] = s
        return m

    ma, mb = by_step(a), by_step(b)
    step_ids = []
    for s in a["spans"] + b["spans"]:
        if s["step_id"] not in step_ids:
            step_ids.append(s["step_id"])

    span_rows = []
    for sid in step_ids:
        sa, sb = ma.get(sid), mb.get(sid)
        row = {"step_id": sid,
               "a_status": sa["status"] if sa else None,
               "b_status": sb["status"] if sb else None,
               "a_exit_code": sa["exit_code"] if sa else None,
               "b_exit_code": sb["exit_code"] if sb else None,
               "a_side_effect": sa["side_effect"] if sa else None,
               "b_side_effect": sb["side_effect"] if sb else None,
               "a_snapshot_hash": sa["snapshot"]["manifest_hash"] if sa else None,
               "b_snapshot_hash": sb["snapshot"]["manifest_hash"] if sb else None,
               "snapshot_same": bool(sa and sb and
                                     sa["snapshot"]["manifest_hash"] ==
                                     sb["snapshot"]["manifest_hash"]),
               "file_diff": None}
        if sa and sb:
            row["file_diff"] = diff_manifests(sa["snapshot"]["manifest"],
                                              sb["snapshot"]["manifest"])
        span_rows.append(row)

    # 최종 산출물 비교: 각 실행의 마지막 스팬 스냅샷 기준
    final_a = a["spans"][-1] if a["spans"] else None
    final_b = b["spans"][-1] if b["spans"] else None
    artifact = {"added": [], "removed": [], "modified": [], "unchanged": [],
                "diffs": {}}
    if final_a and final_b:
        artifact.update(diff_manifests(final_a["snapshot"]["manifest"],
                                       final_b["snapshot"]["manifest"]))
        for rel in artifact["modified"]:
            ta = _read_snapshot_text(final_a["snapshot"]["dir"], rel)
            tb = _read_snapshot_text(final_b["snapshot"]["dir"], rel)
            if ta is not None and tb is not None:
                artifact["diffs"][rel] = text_diff(ta, tb, rel)
            else:
                artifact["diffs"][rel] = "(바이너리이거나 너무 커서 텍스트 diff 생략)"

    skipped_b = [s["span_id"] for s in b["spans"]
                 if s["status"] == "skipped_side_effect"]
    skipped_a = [s["span_id"] for s in a["spans"]
                 if s["status"] == "skipped_side_effect"]
    identical = (not artifact["added"] and not artifact["removed"]
                 and not artifact["modified"])
    return {
        "tool": TOOL, "compared_at": now_iso(),
        "run_a": run_a_id, "run_b": run_b_id,
        "a_kind": a.get("kind"), "b_kind": b.get("kind"),
        "b_parent": b.get("parent_run_id"), "b_fork_from_span": b.get("fork_from_span"),
        "identical_artifacts": identical,
        "span_comparison": span_rows,
        "final_artifacts": artifact,
        "side_effect_notes": {
            "a_skipped_side_effect": skipped_a,
            "b_skipped_side_effect": skipped_b,
            "note": ("side_effect 스팬은 포크 재실행에서 제외되어 실행되지 않았음. "
                     "해당 스팬이 만들던 외부 부작용(네트워크 호출·외부 전송 등)은 "
                     "포크 실행에서 재현되지 않으며, 그로 인한 산출물 차이는 "
                     "위 비교에 그대로 드러난다."),
        },
    }


def write_compare_reports(report: dict, md_path: Path) -> Path:
    json_path = md_path.with_suffix(".json")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    fa = report["final_artifacts"]
    verdict = "IDENTICAL" if report["identical_artifacts"] else "DIFFERENT"
    lines = [f"# 크로노포크 비교 리포트 — {verdict}", "",
             f"- 비교 시각: {report['compared_at']}",
             f"- 실행 A: `{report['run_a']}` ({report['a_kind']})",
             f"- 실행 B: `{report['run_b']}` ({report['b_kind']}"
             + (f", 부모 `{report['b_parent']}`, 포크 지점 `{report['b_fork_from_span']}`"
                if report.get("b_parent") else "") + ")",
             f"- 최종 산출물 판정: **{verdict}** "
             f"(추가 {len(fa['added'])}, 삭제 {len(fa['removed'])}, "
             f"변경 {len(fa['modified'])}, 동일 {len(fa['unchanged'])})", "",
             "## 최종 산출물 비교 (해시 기준)", ""]
    for label, key in (("추가됨 (B에만 있음)", "added"),
                       ("삭제됨 (A에만 있음)", "removed"),
                       ("변경됨 (해시 다름)", "modified"),
                       ("동일함", "unchanged")):
        lines.append(f"### {label}: {len(fa[key])}개")
        lines += [f"- `{p}`" for p in fa[key]] or ["- (없음)"]
        lines.append("")
    if fa["diffs"]:
        lines += ["## 변경 파일 텍스트 diff", ""]
        for rel, d in fa["diffs"].items():
            lines += [f"### `{rel}`", "", "```diff", d.rstrip("\n"), "```", ""]
    lines += ["## 스팬별 비교", "",
              "| step | A 상태 | B 상태 | A 종료코드 | B 종료코드 | 스냅샷 동일 |",
              "|---|---|---|---|---|---|"]
    for r in report["span_comparison"]:
        lines.append(f"| `{r['step_id']}` | {r['a_status']} | {r['b_status']} | "
                     f"{r['a_exit_code']} | {r['b_exit_code']} | "
                     f"{'예' if r['snapshot_same'] else '아니오'} |")
    sn = report["side_effect_notes"]
    lines += ["", "## 외부 부작용(side_effect) 스팬", "",
              f"- A에서 제외된 스팬: {sn['a_skipped_side_effect'] or '없음'}",
              f"- B에서 제외된 스팬: {sn['b_skipped_side_effect'] or '없음'}",
              f"- 비고: {sn['note']}", ""]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return json_path


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def cmd_run(args) -> int:
    pipeline = load_pipeline(Path(args.pipeline))
    run = run_pipeline(pipeline, Path(args.workdir), Path(args.store),
                       run_id=args.run_id, timeout=args.timeout,
                       stop_on_failure=not args.continue_on_failure)
    print(f"[chronofork] run {run['run_id']} — {run['status']} "
          f"(스팬 {len(run['spans'])}개)")
    for s in run["spans"]:
        print(f"  {s['span_id']}: {s['status']} exit={s['exit_code']} "
              f"({s['duration_s']}s) snapshot={s['snapshot']['manifest_hash'][:12]}…")
    print(f"[chronofork] 기록: {run_dir_of(Path(args.store).resolve(), run['run_id']) / 'run.json'}")
    return 0 if run["status"] == "ok" else 1


def cmd_fork(args) -> int:
    override = load_pipeline(Path(args.pipeline)) if args.pipeline else None
    run = fork_run(Path(args.store), args.run, args.from_span,
                   workdir=Path(args.workdir) if args.workdir else None,
                   pipeline_override=override, run_id=args.run_id,
                   timeout=args.timeout, include_span=args.include_span,
                   use_git_worktree=args.git_worktree,
                   stop_on_failure=not args.continue_on_failure)
    print(f"[chronofork] fork {run['run_id']} — {run['status']} "
          f"(부모 {run['parent_run_id']}, 포크 지점 {run['fork_from_span']})")
    print(f"  복원: {run['restore'].get('restored_from')} "
          f"restore_ok={run['restore'].get('restore_ok')} → {run['workdir']}")
    for s in run["spans"]:
        tag = "상속" if s.get("inherited") else "실행"
        print(f"  {s['span_id']}: {s['status']} [{tag}] exit={s['exit_code']}")
    if run.get("skipped_side_effect_spans"):
        print(f"  side_effect 제외: {run['skipped_side_effect_spans']}")
    print(f"[chronofork] 기록: {run_dir_of(Path(args.store).resolve(), run['run_id']) / 'run.json'}")
    return 0 if run["status"] == "ok" else 1


def cmd_compare(args) -> int:
    report = compare_runs(Path(args.store), args.a, args.b)
    json_path = write_compare_reports(report, Path(args.report))
    fa = report["final_artifacts"]
    verdict = "IDENTICAL" if report["identical_artifacts"] else "DIFFERENT"
    print(f"[chronofork] compare {args.a} vs {args.b} — {verdict} "
          f"(추가 {len(fa['added'])}, 삭제 {len(fa['removed'])}, "
          f"변경 {len(fa['modified'])}, 동일 {len(fa['unchanged'])})")
    print(f"  B side_effect 제외: {report['side_effect_notes']['b_skipped_side_effect'] or '없음'}")
    print(f"[chronofork] 리포트: {args.report} / {json_path}")
    if args.fail_on_diff and not report["identical_artifacts"]:
        return 1
    return 0


def cmd_list(args) -> int:
    store = Path(args.store).resolve()
    runs_dir = store / "runs"
    if not runs_dir.is_dir():
        print("[chronofork] 실행 기록 없음")
        return 0
    for rd in sorted(runs_dir.iterdir()):
        rj = rd / "run.json"
        if not rj.is_file():
            continue
        r = json.loads(rj.read_text(encoding="utf-8"))
        extra = (f" 부모={r['parent_run_id']} 포크={r.get('fork_from_span')}"
                 if r.get("parent_run_id") else "")
        print(f"{r['run_id']}  {r.get('kind')}  {r.get('status')}  "
              f"스팬 {len(r.get('spans', []))}개{extra}")
    return 0


def cmd_show(args) -> int:
    run = load_run(Path(args.store).resolve(), args.run)
    print(json.dumps(run, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        description="크로노포크: 실행 스팬 기록 · 포크 재실행 · 산출물 비교")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="파이프라인을 실행하며 스팬·스냅샷을 기록")
    p.add_argument("--pipeline", required=True, help="파이프라인 JSON 경로")
    p.add_argument("--workdir", required=True, help="작업 디렉터리")
    p.add_argument("--store", required=True, help="크로노포크 스토어 디렉터리")
    p.add_argument("--run-id", default=None, help="실행 id (생략 시 자동)")
    p.add_argument("--timeout", type=float, default=120.0, help="단계 타임아웃 초")
    p.add_argument("--continue-on-failure", action="store_true",
                   help="단계 실패 시에도 다음 단계를 계속 실행")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("fork", help="과거 스팬 지점에서 분기해 이후 단계만 재실행")
    p.add_argument("--store", required=True, help="크로노포크 스토어 디렉터리")
    p.add_argument("--run", required=True, help="원본 실행 id")
    p.add_argument("--from-span", required=True,
                   help="포크 지점 스팬 id 또는 step id (이 스팬 이후 단계 재실행)")
    p.add_argument("--workdir", default=None,
                   help="포크 작업 디렉터리 (생략 시 원본 옆에 자동 생성)")
    p.add_argument("--pipeline", default=None,
                   help="교체할 파이프라인 JSON (생략 시 원본 파이프라인 재사용)")
    p.add_argument("--run-id", default=None, help="포크 실행 id (생략 시 자동)")
    p.add_argument("--timeout", type=float, default=120.0, help="단계 타임아웃 초")
    p.add_argument("--include-span", action="store_true",
                   help="포크 스팬 자체부터 재실행 (직전 스냅샷으로 복원)")
    p.add_argument("--git-worktree", action="store_true",
                   help="가능하면 git worktree 생성을 시도 (실패 시 스냅샷 복원)")
    p.add_argument("--continue-on-failure", action="store_true",
                   help="단계 실패 시에도 다음 단계를 계속 실행")
    p.set_defaults(fn=cmd_fork)

    p = sub.add_parser("compare", help="두 실행의 산출물을 해시/diff로 비교")
    p.add_argument("--store", required=True, help="크로노포크 스토어 디렉터리")
    p.add_argument("--a", required=True, help="기준 실행 id")
    p.add_argument("--b", required=True, help="비교 실행 id (보통 포크)")
    p.add_argument("--report", default="chronofork_compare.md",
                   help="Markdown 리포트 경로 (.json도 함께 생성)")
    p.add_argument("--fail-on-diff", action="store_true",
                   help="산출물이 다르면 종료 코드 1")
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("list", help="스토어의 실행 목록")
    p.add_argument("--store", required=True)
    p.set_defaults(fn=cmd_list)

    p = sub.add_parser("show", help="실행 기록 JSON 출력")
    p.add_argument("--store", required=True)
    p.add_argument("--run", required=True)
    p.set_defaults(fn=cmd_show)

    args = ap.parse_args()
    try:
        return args.fn(args)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as e:
        print(f"[chronofork] 오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
