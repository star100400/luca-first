#!/usr/bin/env python3
"""
rehearsal_gate.py — 루루 크루 특화 기능 「임무 리허설 게이트」

실제 임무를 실행하기 전에, 임무 정의를 격리 샌드박스(임시 디렉터리)에서
드라이런으로 리허설한다. 원본 파일은 절대 건드리지 않는다(해시로 검증).

기능:
  1. 드라이런 시뮬레이션: 입력 파일을 샌드박스에 복사한 뒤 단계 실행,
     각 단계 성공/실패·산출물 기록
  2. 프리모템 체크리스트: "이 임무가 실패한다면 왜인가" 사전 점검 항목 자동 도출
     (mission_gate.py의 임무 유형 체크리스트와 연동)
  3. 교란 시나리오 주입: 입력 누락 / 읽기 전용(권한) / 네트워크 단절 / 입력 손상
  4. 실행 하네스 문서: 단계 체크리스트·중단 조건·복구 절차 마크다운 생성

사용 예:
  python3 rehearsal_gate.py sample --out /tmp/demo
  python3 rehearsal_gate.py validate /tmp/demo/mission.json
  python3 rehearsal_gate.py premortem /tmp/demo/mission.json
  python3 rehearsal_gate.py run /tmp/demo/mission.json --perturb missing_input --perturb network_offline
  python3 rehearsal_gate.py harness /tmp/demo/mission.json --out harness.md

종료 코드: 0=리허설 통과/성공, 1=리허설 실패/검증 실패, 2=사용법 오류
"""
import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
BASE_DIR = Path(__file__).resolve().parent
OPS_DIR = BASE_DIR.parent

ACTIONS = {"read", "write", "append", "copy", "mkdir", "delete", "run", "http_get", "assert_exists"}
PERTURBATIONS = {"missing_input", "readonly", "network_offline", "corrupt_input", "empty_input"}

# mission_gate 연동: 임무 유형 체크리스트 재사용 (없어도 단독 동작)
MISSION_GATE_CHECKLISTS = {}
try:
    sys.path.insert(0, str(OPS_DIR))
    import mission_gate as _mg  # noqa: E402
    MISSION_GATE_CHECKLISTS = _mg.CHECKLISTS
except Exception:
    MISSION_GATE_CHECKLISTS = {}


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 임무 정의 검증
class MissionError(Exception):
    pass


def load_mission(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise MissionError(f"임무 파일 없음: {path}")
    except json.JSONDecodeError as e:
        raise MissionError(f"임무 JSON 파싱 실패: {e}")
    validate_mission(data)
    data["_mission_path"] = str(path.resolve())
    return data


def validate_mission(m: dict) -> None:
    if not isinstance(m, dict):
        raise MissionError("임무 정의는 객체여야 합니다")
    if not str(m.get("name", "")).strip():
        raise MissionError("name이 비어 있습니다")
    steps = m.get("steps")
    if not isinstance(steps, list) or not steps:
        raise MissionError("steps는 비어 있지 않은 리스트여야 합니다")
    seen = set()
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            raise MissionError(f"steps[{i}]가 객체가 아님")
        sid = s.get("id")
        if not sid or not isinstance(sid, str):
            raise MissionError(f"steps[{i}]에 id 없음")
        if sid in seen:
            raise MissionError(f"단계 id 중복: {sid}")
        seen.add(sid)
        act = s.get("action")
        if act not in ACTIONS:
            raise MissionError(f"단계 {sid}: 알 수 없는 action '{act}' (허용: {sorted(ACTIONS)})")
        req = {"read": ["path"], "write": ["path", "content"], "append": ["path", "content"],
               "copy": ["src", "dst"], "mkdir": ["path"], "delete": ["path"],
               "run": ["command"], "http_get": ["url"], "assert_exists": ["path"]}[act]
        for f in req:
            if f not in s:
                raise MissionError(f"단계 {sid}({act})에 필수 필드 '{f}' 없음")
        if act == "run" and not (isinstance(s["command"], list) and s["command"]):
            raise MissionError(f"단계 {sid}: command는 비어 있지 않은 리스트(argv)여야 합니다")
        if "critical" in s and not isinstance(s["critical"], bool):
            raise MissionError(f"단계 {sid}: critical은 불리언이어야 합니다")
    inputs = m.get("inputs", [])
    if inputs is not None and not isinstance(inputs, list):
        raise MissionError("inputs는 리스트여야 합니다")
    mtype = m.get("type")
    if mtype is not None and MISSION_GATE_CHECKLISTS and mtype not in MISSION_GATE_CHECKLISTS:
        raise MissionError(f"알 수 없는 임무 type '{mtype}' (허용: {sorted(MISSION_GATE_CHECKLISTS)})")


def mission_base_dir(m: dict) -> Path:
    wd = m.get("workdir")
    mp = Path(m["_mission_path"]).parent
    if wd:
        p = Path(wd)
        return p if p.is_absolute() else (mp / p).resolve()
    return mp


def collect_inputs(m: dict) -> list:
    """명시 inputs + 단계가 참조하는 기존 입력 경로를 모은다."""
    base = mission_base_dir(m)
    rels = []
    for r in m.get("inputs") or []:
        if r not in rels:
            rels.append(r)
    produced = set()
    for s in m["steps"]:
        act = s["action"]
        for key in ("path", "src"):
            if act in ("read", "copy", "assert_exists") and key in s:
                rel = s[key]
                if rel not in produced and rel not in rels and (base / rel).exists():
                    rels.append(rel)
        if act in ("write", "append", "mkdir"):
            produced.add(s["path"])
        if act == "copy":
            produced.add(s["dst"])
        if act == "http_get" and s.get("save_to"):
            produced.add(s["save_to"])
    return rels


# ---------------------------------------------------------------- 프리모템
PREMORTEM_RULES = {
    "read": [("입력 파일이 없거나 경로가 바뀌었다", "입력 파일 존재·경로를 실행 직전 확인한다"),
             ("파일 인코딩/형식이 기대와 다르다", "샘플 입력으로 파싱을 미리 확인한다")],
    "write": [("출력 경로에 쓰기 권한이 없다", "출력 디렉터리 쓰기 권한을 확인한다"),
              ("기존 파일을 덮어써 원본을 잃는다", "덮어쓰기 전 백업/버전 규칙을 정한다")],
    "append": [("중복 실행 시 내용이 두 번 붙는다", "멱등성(재실행 안전성)을 확인한다")],
    "copy": [("복사 원본이 없거나 대상이 이미 있다", "원본 존재와 대상 충돌 정책을 확인한다")],
    "mkdir": [("디렉터리가 이미 있거나 부모 권한이 없다", "exist_ok 정책과 부모 경로를 확인한다")],
    "delete": [("잘못된 경로를 지워 복구 불가", "삭제 대상 목록을 사람이 먼저 확인한다")],
    "run": [("스크립트가 실패하거나 타임아웃난다", "종료 코드·타임아웃·재시도 정책을 정한다"),
            ("스크립트가 샌드박스 밖을 건드린다", "작업 디렉터리와 상대 경로 사용을 강제한다")],
    "http_get": [("네트워크 단절·서버 오류·타임아웃", "재시도와 오프라인 대체 경로를 준비한다"),
                 ("응답 형식이 바뀌었다", "응답 스키마 검증을 넣는다")],
    "assert_exists": [("선행 단계 산출물이 생성되지 않았다", "선행 단계 성공을 먼저 게이트로 확인한다")],
}


def build_premortem(m: dict) -> list:
    items = []
    items.append({"id": "pm_inputs", "scope": "공통", "risk": "입력 파일 누락/경로 변경으로 첫 단계부터 실패",
                  "check": "모든 입력 파일 존재를 실행 직전 assert로 확인한다", "severity": "high"})
    items.append({"id": "pm_original", "scope": "공통", "risk": "실행 중 원본 파일이 오염·훼손된다",
                  "check": "원본 해시를 실행 전후 비교하고 작업은 복사본에서만 한다", "severity": "high"})
    items.append({"id": "pm_partial", "scope": "공통", "risk": "중간 실패 후 부분 산출물이 남아 상태를 오염시킨다",
                  "check": "실패 시 중단·롤백 절차를 하네스에 명시한다", "severity": "medium"})
    for s in m["steps"]:
        for j, (risk, check) in enumerate(PREMORTEM_RULES.get(s["action"], [])):
            items.append({"id": f"pm_{s['id']}_{j}", "scope": f"단계 {s['id']} ({s['action']})",
                          "risk": risk, "check": check,
                          "severity": "high" if s.get("critical", True) else "medium"})
    # mission_gate 유형 체크리스트 연동
    mtype = m.get("type")
    if mtype and mtype in MISSION_GATE_CHECKLISTS:
        for item_id, name, criteria in MISSION_GATE_CHECKLISTS[mtype]:
            items.append({"id": f"gate_{item_id}", "scope": f"임무 유형 게이트({mtype})",
                          "risk": f"검수 항목 미충족: {name}", "check": criteria, "severity": "medium"})
    return items


# ---------------------------------------------------------------- 샌드박스 실행
def resolve_in_sandbox(sandbox: Path, rel: str) -> Path:
    p = (sandbox / rel).resolve()
    if sandbox.resolve() not in p.parents and p != sandbox.resolve():
        raise MissionError(f"경로 탈출 차단: '{rel}'은 샌드박스 밖을 가리킵니다")
    return p


def snapshot_tree(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = {"sha256": sha256_file(p), "size": p.stat().st_size}
    return out


def prepare_sandbox(m: dict, sandbox: Path) -> dict:
    base = mission_base_dir(m)
    copied = {}
    for rel in collect_inputs(m):
        src = base / rel
        if not src.exists():
            continue
        dst = resolve_in_sandbox(sandbox, rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(src, dst)
        copied[rel] = sha256_file(src) if src.is_file() else "dir"
    return copied


def apply_perturbation(name: str, target, m: dict, sandbox: Path) -> str:
    inputs = collect_inputs(m)
    tgt = target or (inputs[0] if inputs else None)
    if name == "missing_input":
        if not tgt:
            return "주입 생략: 대상 입력 없음"
        p = resolve_in_sandbox(sandbox, tgt)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
        return f"입력 삭제: {tgt}"
    if name == "empty_input":
        if not tgt:
            return "주입 생략: 대상 입력 없음"
        p = resolve_in_sandbox(sandbox, tgt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"")
        return f"입력 비움: {tgt}"
    if name == "corrupt_input":
        if not tgt:
            return "주입 생략: 대상 입력 없음"
        p = resolve_in_sandbox(sandbox, tgt)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\xff\xfe\x00CORRUPT\x00\xff" * 8)
        return f"입력 손상: {tgt}"
    if name == "readonly":
        # 대상: 지정 경로, 없으면 첫 write/append 단계의 부모 디렉터리, 그것도 없으면 첫 입력
        if not target:
            tgt = None
            for s in m["steps"]:
                if s["action"] in ("write", "append"):
                    tgt = str(Path(s["path"]).parent) or "."
                    break
            if tgt is None:
                tgt = inputs[0] if inputs else "."
        p = resolve_in_sandbox(sandbox, tgt or ".")
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
        if p.is_dir():
            os.chmod(p, 0o555)
            for f in p.iterdir():
                if f.is_file():
                    os.chmod(f, 0o444)
        else:
            os.chmod(p, 0o444)
        return f"읽기 전용화: {tgt or '.'}"
    if name == "network_offline":
        return "네트워크 단절 모의 (http_get 실패 + 무효 프록시 환경)"
    return f"알 수 없는 교란: {name}"


def assert_writable(p: Path) -> None:
    """권한 비트 기반 쓰기 가능 검사. root 실행 환경에서도 읽기 전용 교란이
    결정적으로 동작하도록 OS 권한 거부와 별개로 모드 비트를 직접 검사한다."""
    target = p if p.exists() else None
    anc = p
    while not anc.exists():
        anc = anc.parent
    for cand in [target, anc]:
        if cand is not None and not (cand.stat().st_mode & stat.S_IWUSR):
            raise PermissionError(f"읽기 전용 경로에 쓰기 시도: {cand.name} (권한 실패 모의)")


def exec_step(s: dict, sandbox: Path, offline: bool, default_timeout: int) -> dict:
    rec = {"id": s["id"], "action": s["action"], "critical": s.get("critical", True),
           "status": "failed", "detail": "", "artifacts": []}
    try:
        act = s["action"]
        if act == "read":
            p = resolve_in_sandbox(sandbox, s["path"])
            if not p.is_file():
                raise MissionError(f"파일 없음: {s['path']}")
            text = p.read_text(encoding=s.get("encoding", "utf-8"))
            exp = s.get("expect_contains")
            if exp and exp not in text:
                raise MissionError(f"기대 문자열 없음: {exp!r}")
            rec["detail"] = f"{len(text)}자 읽음"
        elif act == "write":
            p = resolve_in_sandbox(sandbox, s["path"])
            assert_writable(p)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(s["content"], encoding="utf-8")
            rec["artifacts"].append(s["path"])
            rec["detail"] = f"{p.stat().st_size}바이트 기록"
        elif act == "append":
            p = resolve_in_sandbox(sandbox, s["path"])
            if not p.is_file():
                raise MissionError(f"파일 없음: {s['path']}")
            assert_writable(p)
            with open(p, "a", encoding="utf-8") as f:
                f.write(s["content"])
            rec["artifacts"].append(s["path"])
        elif act == "copy":
            src = resolve_in_sandbox(sandbox, s["src"])
            dst = resolve_in_sandbox(sandbox, s["dst"])
            if not src.is_file():
                raise MissionError(f"복사 원본 없음: {s['src']}")
            assert_writable(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            rec["artifacts"].append(s["dst"])
        elif act == "mkdir":
            mp_ = resolve_in_sandbox(sandbox, s["path"])
            assert_writable(mp_)
            mp_.mkdir(parents=True, exist_ok=True)
            rec["artifacts"].append(s["path"])
        elif act == "delete":
            p = resolve_in_sandbox(sandbox, s["path"])
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
            else:
                raise MissionError(f"삭제 대상 없음: {s['path']}")
        elif act == "assert_exists":
            p = resolve_in_sandbox(sandbox, s["path"])
            if not p.exists():
                raise MissionError(f"산출물 없음: {s['path']}")
            rec["detail"] = "존재 확인"
        elif act == "http_get":
            if offline:
                raise MissionError("네트워크 단절 모의: 연결 실패 (교란 주입)")
            req = urllib.request.Request(s["url"], headers={"User-Agent": "rehearsal-gate/1.0"})
            with urllib.request.urlopen(req, timeout=s.get("timeout", 10)) as r:
                body = r.read()
            rec["detail"] = f"HTTP {r.status}, {len(body)}바이트"
            if s.get("save_to"):
                p = resolve_in_sandbox(sandbox, s["save_to"])
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(body)
                rec["artifacts"].append(s["save_to"])
        elif act == "run":
            argv = [str(a).replace("{sandbox}", str(sandbox)) for a in s["command"]]
            env = dict(os.environ)
            env["REHEARSAL_SANDBOX"] = str(sandbox)
            if offline:
                env["REHEARSAL_OFFLINE"] = "1"
                env["http_proxy"] = env["https_proxy"] = env["HTTP_PROXY"] = env["HTTPS_PROXY"] = "http://127.0.0.1:9"
            timeout = s.get("timeout", default_timeout)
            proc = subprocess.run(argv, cwd=str(sandbox), env=env, capture_output=True,
                                  text=True, timeout=timeout)
            rec["detail"] = (f"exit={proc.returncode} stdout={proc.stdout.strip()[:200]!r} "
                             f"stderr={proc.stderr.strip()[:200]!r}")
            if proc.returncode != s.get("expect_exit", 0):
                raise MissionError(f"종료 코드 {proc.returncode} (기대 {s.get('expect_exit', 0)}): {proc.stderr.strip()[:200]}")
            for a in s.get("produces", []):
                if resolve_in_sandbox(sandbox, a).exists():
                    rec["artifacts"].append(a)
                else:
                    raise MissionError(f"기대 산출물 미생성: {a}")
        rec["status"] = "passed"
    except subprocess.TimeoutExpired:
        rec["detail"] = f"타임아웃 ({s.get('timeout', default_timeout)}초)"
    except (MissionError, OSError, urllib.error.URLError, UnicodeDecodeError) as e:
        rec["detail"] = f"{type(e).__name__}: {e}"
    return rec


def run_rehearsal(m: dict, perturbations: list, keep_sandbox=False, timeout=30) -> dict:
    base = mission_base_dir(m)
    inputs = collect_inputs(m)
    before = {rel: sha256_file(base / rel) for rel in inputs if (base / rel).is_file()}

    def one_run(label, perts):
        sandbox = Path(tempfile.mkdtemp(prefix="rehearsal-"))
        try:
            prepare_sandbox(m, sandbox)
            applied = []
            offline = False
            for name, target in perts:
                applied.append({"perturbation": name, "target": target,
                                "effect": apply_perturbation(name, target, m, sandbox)})
                if name == "network_offline":
                    offline = True
            steps_out = []
            stopped = False
            for s in m["steps"]:
                if stopped:
                    steps_out.append({"id": s["id"], "action": s["action"],
                                      "critical": s.get("critical", True),
                                      "status": "skipped", "detail": "선행 critical 단계 실패로 중단",
                                      "artifacts": []})
                    continue
                rec = exec_step(s, sandbox, offline, timeout)
                steps_out.append(rec)
                if rec["status"] == "failed" and rec["critical"]:
                    stopped = True
            artifacts = snapshot_tree(sandbox)
            passed = all(r["status"] == "passed" for r in steps_out)
            # 우아한 실패: 하네스가 죽지 않고 전 단계 상태가 기록·전파됨.
            # 교란이 임무에 영향이 없으면 affected=False로 구분한다.
            affected = any(r["status"] == "failed" for r in steps_out)
            graceful = all(r["status"] in ("passed", "failed", "skipped") for r in steps_out)
            return {"label": label, "perturbations": applied, "steps": steps_out,
                    "artifacts": artifacts, "passed": passed, "graceful": graceful,
                    "affected": affected,
                    "sandbox": str(sandbox) if keep_sandbox else None}
        finally:
            if not keep_sandbox:
                # readonly 교란 해제 후 정리
                for root, dirs, files in os.walk(sandbox):
                    os.chmod(root, 0o755)
                    for f in files:
                        try:
                            os.chmod(os.path.join(root, f), 0o644)
                        except OSError:
                            pass
                shutil.rmtree(sandbox, ignore_errors=True)

    runs = [one_run("base", [])]
    for name, target in perturbations:
        runs.append(one_run(f"perturb:{name}", [(name, target)]))

    after = {rel: sha256_file(base / rel) for rel in inputs if (base / rel).is_file()}
    originals_intact = before == after
    base_passed = runs[0]["passed"]
    perturb_ok = all(r["graceful"] for r in runs[1:])
    verdict = "PASS" if (base_passed and originals_intact) else "FAIL"
    return {"mission": m["name"], "type": m.get("type"), "generated_at": now_iso(),
            "inputs": inputs, "originals_intact": originals_intact,
            "original_hashes": before, "runs": runs,
            "premortem": build_premortem(m),
            "perturbations_graceful": perturb_ok, "verdict": verdict}


# ---------------------------------------------------------------- 하네스 문서
def build_harness(m: dict, report: dict = None) -> str:
    pm = build_premortem(m)
    lines = [f"# 실행 하네스 — {m['name']}", "",
             f"> 임무 리허설 게이트 생성 | {now_iso()} | 유형: {m.get('type') or '미지정'}", "",
             "## 1. 단계 체크리스트", ""]
    base_steps = {}
    if report:
        base_steps = {r["id"]: r for r in report["runs"][0]["steps"]}
    for i, s in enumerate(m["steps"], 1):
        crit = "critical" if s.get("critical", True) else "non-critical"
        st = base_steps.get(s["id"], {}).get("status", "미실행")
        lines.append(f"- [ ] {i}. `{s['id']}` ({s['action']}, {crit}) — 리허설: {st}")
        lines.append(f"  - {s.get('description', '설명 없음')}")
    lines += ["", "## 2. 중단 조건 (Abort Conditions)", "",
              "- critical 단계가 하나라도 실패하면 즉시 중단하고 후속 단계를 실행하지 않는다.",
              "- 원본 입력 해시가 실행 전후로 달라지면 즉시 중단하고 원본 오염으로 보고한다.",
              "- 단계가 샌드박스/작업 범위 밖 경로를 건드리려 하면 차단하고 중단한다.",
              "- 기대 산출물(assert_exists/produces)이 없으면 다음 단계로 넘어가지 않는다.",
              "- run 단계가 타임아웃을 초과하면 프로세스를 종료하고 중단한다.", ""]
    lines += ["## 3. 복구 절차 (Recovery)", "",
              "1. 실패 단계의 오류 기록(detail)과 산출물 목록을 확인한다.",
              "2. 입력 누락이면 입력 경로·배포 상태를 복구하고 처음부터 재실행한다 (부분 재실행 금지).",
              "3. 권한 실패면 출력 경로 권한을 복구한 뒤 재실행한다.",
              "4. 네트워크 실패면 재시도 정책(횟수·간격)을 적용하고, 계속 실패하면 오프라인 대체 경로로 전환한다.",
              "5. 부분 산출물은 격리 디렉터리로 옮기거나 삭제한 뒤 재실행해 상태를 오염시키지 않는다.",
              "6. 복구 후 리허설 게이트를 다시 통과해야 실제 실행을 재개한다.", ""]
    lines += ["## 4. 프리모템 체크리스트", "",
              "| 범위 | 실패 가설 | 사전 점검 | 심각도 |", "|---|---|---|---|"]
    for it in pm:
        lines.append(f"| {it['scope']} | {it['risk']} | {it['check']} | {it['severity']} |")
    lines += ["", "## 5. 교란 시나리오", "",
              "- `missing_input`: 입력 파일 삭제 → 첫 참조 단계에서 명확히 실패해야 한다.",
              "- `readonly`: 출력 경로 읽기 전용 → 쓰기 단계가 오류를 기록하고 중단해야 한다.",
              "- `network_offline`: 네트워크 단절 모의 → http_get/run 네트워크 호출이 실패로 기록돼야 한다.",
              "- `corrupt_input` / `empty_input`: 입력 손상·빈 입력 → 파싱/기대값 검사가 잡아내야 한다.", ""]
    if report:
        lines += ["## 6. 리허설 결과 요약", "",
                  f"- 판정: **{report['verdict']}** | 원본 무결성: {'유지' if report['originals_intact'] else '훼손!'} "
                  f"| 교란 우아한 실패: {'예' if report['perturbations_graceful'] else '아니오'}", ""]
        for r in report["runs"]:
            lines.append(f"### 실행: {r['label']}")
            for srec in r["steps"]:
                lines.append(f"- `{srec['id']}`: {srec['status']} — {srec['detail']}")
            lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- CLI
def parse_perturb(spec: str):
    if ":" in spec:
        name, target = spec.split(":", 1)
        return name.strip(), target.strip() or None
    return spec.strip(), None


def cmd_validate(args) -> int:
    try:
        m = load_mission(Path(args.mission))
    except MissionError as e:
        print(f"검증 실패: {e}", file=sys.stderr)
        return 1
    print(f"검증 통과: {m['name']} (단계 {len(m['steps'])}개, 입력 {collect_inputs(m)})")
    return 0


def cmd_premortem(args) -> int:
    try:
        m = load_mission(Path(args.mission))
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    items = build_premortem(m)
    text = "\n".join([f"# 프리모템 — {m['name']}", ""] +
                     [f"- [{it['severity']}] ({it['scope']}) {it['risk']} → 점검: {it['check']}" for it in items])
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"프리모템 저장: {args.out} ({len(items)}항목)")
    else:
        print(text)
    return 0


def cmd_run(args) -> int:
    try:
        m = load_mission(Path(args.mission))
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    perts = []
    for spec in args.perturb or []:
        name, target = parse_perturb(spec)
        if name not in PERTURBATIONS:
            print(f"오류: 알 수 없는 교란 '{name}' (허용: {sorted(PERTURBATIONS)})", file=sys.stderr)
            return 1
        perts.append((name, target))
    report = run_rehearsal(m, perts, keep_sandbox=args.keep_sandbox, timeout=args.timeout)
    print(f"리허설 판정: {report['verdict']} | 원본 무결성: {'유지' if report['originals_intact'] else '훼손'}")
    for r in report["runs"]:
        print(f"[{r['label']}] {'통과' if r['passed'] else '실패'}")
        for srec in r["steps"]:
            print(f"  - {srec['id']}: {srec['status']} — {srec['detail'][:120]}")
    if args.out:
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"리포트 저장: {args.out}")
    if args.harness:
        Path(args.harness).write_text(build_harness(m, report), encoding="utf-8")
        print(f"하네스 저장: {args.harness}")
    return 0 if report["verdict"] == "PASS" else 1


def cmd_harness(args) -> int:
    try:
        m = load_mission(Path(args.mission))
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    md = build_harness(m)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"하네스 저장: {args.out}")
    else:
        print(md)
    return 0


def cmd_sample(args) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "input.txt").write_text("루루 원정대 리허설 입력\n두 번째 줄\n", encoding="utf-8")
    (out / "transform.py").write_text(
        "import pathlib\n"
        "src = pathlib.Path('copied.txt').read_text(encoding='utf-8')\n"
        "pathlib.Path('result.txt').write_text(src.upper(), encoding='utf-8')\n"
        "print('transform done')\n", encoding="utf-8")
    mission = {
        "name": "샘플 임무: 입력 복사·변환·검증", "type": "code",
        "inputs": ["input.txt", "transform.py"],
        "steps": [
            {"id": "s1_read", "action": "read", "path": "input.txt",
             "expect_contains": "리허설", "description": "입력 읽기"},
            {"id": "s2_copy", "action": "copy", "src": "input.txt", "dst": "copied.txt",
             "description": "입력 복사"},
            {"id": "s3_run", "action": "run", "command": ["python3", "transform.py"],
             "produces": ["result.txt"], "description": "변환 스크립트 실행"},
            {"id": "s4_assert", "action": "assert_exists", "path": "result.txt",
             "description": "산출물 확인"},
            {"id": "s5_write", "action": "write", "path": "summary.md",
             "content": "# 요약\n리허설 완료\n", "description": "요약 작성"},
        ],
    }
    (out / "mission.json").write_text(json.dumps(mission, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"샘플 생성: {out}/mission.json (+ input.txt, transform.py)")
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="rehearsal_gate.py", description="임무 리허설 게이트")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("validate", help="임무 정의 검증"); s.add_argument("mission"); s.set_defaults(func=cmd_validate)
    s = sub.add_parser("premortem", help="프리모템 체크리스트 생성")
    s.add_argument("mission"); s.add_argument("--out"); s.set_defaults(func=cmd_premortem)
    s = sub.add_parser("run", help="샌드박스 드라이런 (+교란 주입)")
    s.add_argument("mission")
    s.add_argument("--perturb", action="append", help="교란: missing_input|readonly|network_offline|corrupt_input|empty_input[:대상]")
    s.add_argument("--out", help="JSON 리포트 경로"); s.add_argument("--harness", help="하네스 md 경로")
    s.add_argument("--keep-sandbox", action="store_true"); s.add_argument("--timeout", type=int, default=30)
    s.set_defaults(func=cmd_run)
    s = sub.add_parser("harness", help="실행 하네스 문서 생성")
    s.add_argument("mission"); s.add_argument("--out"); s.set_defaults(func=cmd_harness)
    s = sub.add_parser("sample", help="샘플 임무 생성"); s.add_argument("--out", required=True); s.set_defaults(func=cmd_sample)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
