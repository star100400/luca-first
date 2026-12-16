#!/usr/bin/env python3
"""test_composite.py — 크로노포크 강화 검수 복합 테스트.

변수 10가지를 하나의 복합 시나리오(기록 → 작업 디렉터리 훼손 → 중간 스팬 포크
→ 재실행 → 비교 + 실패 파이프라인)로 한 번에 전부 검증한다.
하나라도 실패하면 종료 코드 1. 전부 통과해야 0.

검증 변수:
  V1  스팬 기록 완전성 (필수 필드·종료 코드·입력/출력 해시)
  V2  스냅샷 해시·복사본 정확성 (manifest 재계산 대조)
  V3  스냅샷 복원 충실도 (훼손된 작업 디렉터리 대신 스냅샷 상태로 재실행)
  V4  포크 후 원본 실행 기록 보존 (run.json·스냅샷 해시 불변)
  V5  포크는 이후 단계만 재실행 (상속 스팬 표시 + 실행 카운터로 증명)
  V6  side_effect 스팬 포크 제외 + 리포트 명시
  V7  비교 리포트가 변경 파일을 해시·텍스트 diff로 탐지
  V8  비교 리포트가 추가/삭제 파일을 정확히 탐지
  V9  실패 스팬 기록·파이프라인 중단 (종료 코드 3, 이후 단계 미실행)
  V10 포크 계보·시각 무결성 (부모 연결, 인덱스 연속성, 시각 단조성, 복원 해시 일치)

실행: python3 test_composite.py
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "chronofork.py"

VARIABLES = [
    ("V1", "스팬 기록 완전성"),
    ("V2", "스냅샷 해시·복사본 정확성"),
    ("V3", "스냅샷 복원 충실도"),
    ("V4", "포크 후 원본 기록 보존"),
    ("V5", "이후 단계만 재실행"),
    ("V6", "side_effect 스팬 제외·명시"),
    ("V7", "비교: 변경 파일·diff 탐지"),
    ("V8", "비교: 추가/삭제 파일 탐지"),
    ("V9", "실패 스팬 기록·파이프라인 중단"),
    ("V10", "포크 계보·시각 무결성"),
]

RESULTS = {}


def check(var, fn):
    try:
        detail = fn()
        RESULTS[var] = (True, detail or "")
    except AssertionError as e:
        RESULTS[var] = (False, f"단언 실패: {e}")
    except Exception as e:  # noqa: BLE001
        RESULTS[var] = (False, f"{type(e).__name__}: {e}")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    return sha256_bytes(p.read_bytes())


def manifest_hash_independent(manifest) -> str:
    h = hashlib.sha256()
    for e in sorted(manifest, key=lambda x: x["path"]):
        h.update(f"{e['path']}:{e['sha256']}:{e['size']}\n".encode("utf-8"))
    return h.hexdigest()


def run_cli(*args, expect=0):
    p = subprocess.run([sys.executable, str(TOOL), *args],
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == expect, (
        f"CLI {args} 종료 코드 {p.returncode} (기대 {expect})\n"
        f"stdout: {p.stdout[-500:]}\nstderr: {p.stderr[-500:]}")
    return p


def py(code: str):
    return [sys.executable, "-c", code]


def build_pipelines():
    base_steps = [
        {"id": "prepare", "name": "입력 준비",
         "command": py("open('input.txt','w').write('alpha\\nbeta\\n')\n"
                       "open('counter_step1.txt','a').write('run\\n')\n"
                       "open('to_delete.txt','w').write('obsolete\\n')\n"),
         "inputs": [], "outputs": ["input.txt", "to_delete.txt"],
         "side_effect": False},
        {"id": "transform", "name": "대문자 변환",
         "command": py("data=open('input.txt').read()\n"
                       "open('mid.txt','w').write(data.upper())\n"
                       "open('counter_step2.txt','a').write('run\\n')\n"),
         "inputs": ["input.txt"], "outputs": ["mid.txt"],
         "side_effect": False},
        {"id": "produce", "name": "결과 생산",
         "command": py("import os\n"
                       "mid=open('mid.txt').read()\n"
                       "open('result.txt','w').write(mid+'suffix='+os.environ.get('SUFFIX','?')+'\\n')\n"
                       "open('counter_step3.txt','a').write('run\\n')\n"),
         "inputs": ["mid.txt"], "outputs": ["result.txt"],
         "env": {"SUFFIX": "v1"}, "side_effect": False},
        {"id": "notify", "name": "외부 알림 전송",
         "command": py("open('external_marker.txt','w').write('sent\\n')\n"
                       "open('external_counter.txt','a').write('sent\\n')\n"),
         "inputs": ["result.txt"], "outputs": ["external_marker.txt"],
         "side_effect": True},
        {"id": "finalize", "name": "마무리",
         "command": py("res=open('result.txt').read()\n"
                       "open('final.txt','w').write('FINAL\\n'+res)\n"),
         "inputs": ["result.txt"], "outputs": ["final.txt"],
         "side_effect": False},
    ]
    orig = {"name": "composite-demo", "steps": base_steps}
    fork_steps = json.loads(json.dumps(base_steps))  # 깊은 복사
    fork_steps[2]["env"] = {"SUFFIX": "v2"}
    fork_steps[4]["command"] = py(
        "import os\n"
        "res=open('result.txt').read()\n"
        "open('final.txt','w').write('FINAL\\n'+res)\n"
        "open('fork_only.txt','w').write('fork only\\n')\n"
        "os.remove('to_delete.txt')\n")
    fork_steps[4]["outputs"] = ["final.txt", "fork_only.txt"]
    fork = {"name": "composite-demo-fork", "steps": fork_steps}

    fail = {"name": "fail-demo", "steps": [
        {"id": "ok1", "command": py("open('a.txt','w').write('a\\n')\n"),
         "outputs": ["a.txt"]},
        {"id": "boom", "command": py("import sys\nopen('boom.txt','w').write('boom\\n')\nsys.exit(3)\n"),
         "outputs": ["boom.txt"]},
        {"id": "never", "command": py("open('never.txt','w').write('never\\n')\n"),
         "outputs": ["never.txt"]},
    ]}
    return orig, fork, fail


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="chronofork-test-"))
    store = tmp / "store"
    work = tmp / "work"
    work_fork = tmp / "work-fork"
    work_fail = tmp / "work-fail"
    print(f"[test] 임시 디렉터리: {tmp}")

    orig_pipe, fork_pipe, fail_pipe = build_pipelines()
    (tmp / "pipeline.json").write_text(json.dumps(orig_pipe, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "pipeline_fork.json").write_text(json.dumps(fork_pipe, ensure_ascii=False, indent=2), encoding="utf-8")
    (tmp / "pipeline_fail.json").write_text(json.dumps(fail_pipe, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 1) 원본 실행 기록 ----
    run_cli("run", "--pipeline", str(tmp / "pipeline.json"),
            "--workdir", str(work), "--store", str(store), "--run-id", "orig1")
    orig_run_path = store / "runs" / "orig1" / "run.json"
    orig = json.loads(orig_run_path.read_text(encoding="utf-8"))

    # 원본 보존 검증용 지문 (포크 전)
    orig_run_bytes_hash = sha256_file(orig_run_path)
    orig_snap_hashes = {s["span_id"]: s["snapshot"]["manifest_hash"] for s in orig["spans"]}

    # ---- 2) 작업 디렉터리 훼손: 복원이 진짜 스냅샷에서 오는지 증명 ----
    (work / "mid.txt").write_text("CORRUPTED\n", encoding="utf-8")
    (work / "input.txt").unlink()
    (work / "junk.txt").write_text("junk\n", encoding="utf-8")

    # ---- 3) 중간 스팬(s002-transform)에서 포크 ----
    run_cli("fork", "--store", str(store), "--run", "orig1",
            "--from-span", "s002-transform", "--workdir", str(work_fork),
            "--pipeline", str(tmp / "pipeline_fork.json"), "--run-id", "fork1")
    fork = json.loads((store / "runs" / "fork1" / "run.json").read_text(encoding="utf-8"))

    # ---- 4) 비교 ----
    report_md = tmp / "compare.md"
    run_cli("compare", "--store", str(store), "--a", "orig1", "--b", "fork1",
            "--report", str(report_md))
    compare = json.loads((tmp / "compare.json").read_text(encoding="utf-8"))
    report_text = report_md.read_text(encoding="utf-8")

    # ---- 5) 실패 파이프라인 ----
    run_cli("run", "--pipeline", str(tmp / "pipeline_fail.json"),
            "--workdir", str(work_fail), "--store", str(store),
            "--run-id", "fail1", expect=1)
    failrun = json.loads((store / "runs" / "fail1" / "run.json").read_text(encoding="utf-8"))

    spans = {s["step_id"]: s for s in orig["spans"]}
    fspans = {s["step_id"]: s for s in fork["spans"]}

    # ================= V1 =================
    def v1():
        required = {"span_id", "step_id", "index", "started_at", "ended_at",
                    "duration_s", "command", "inputs", "outputs", "exit_code",
                    "status", "side_effect", "snapshot"}
        assert len(orig["spans"]) == 5, f"스팬 수 {len(orig['spans'])}"
        for s in orig["spans"]:
            missing = required - set(s)
            assert not missing, f"{s['span_id']} 누락 필드 {missing}"
            assert s["status"] == "ok" and s["exit_code"] == 0, s["span_id"]
            assert s["started_epoch"] <= s["ended_epoch"] and s["duration_s"] >= 0
            assert s["snapshot"]["manifest"] and s["snapshot"]["manifest_hash"]
        # 입력 해시: transform의 input.txt 해시 = 실제 내용 해시
        inp = spans["transform"]["inputs"][0]
        assert inp["path"] == "input.txt" and inp["exists"], inp
        assert inp["sha256"] == sha256_bytes(b"alpha\nbeta\n"), inp
        # 출력 해시: produce의 result.txt
        out = spans["produce"]["outputs"][0]
        assert out["exists"] and out["sha256"] == sha256_bytes(b"ALPHA\nBETA\nsuffix=v1\n"), out
        # side_effect 플래그 기록
        assert spans["notify"]["side_effect"] is True
        assert spans["produce"]["side_effect"] is False
        # discovered_outputs: 선언 안 한 counter 파일도 탐지
        assert "counter_step1.txt" in spans["prepare"]["discovered_outputs"]["added"]
        return "스팬 5개 필수 필드·입출력 해시·side_effect 플래그 확인"
    check("V1", v1)

    # ================= V2 =================
    def v2():
        for s in orig["spans"]:
            snap = s["snapshot"]
            files_dir = Path(snap["files_dir"])
            assert files_dir.is_dir(), f"{s['span_id']} 스냅샷 복사본 없음"
            assert manifest_hash_independent(snap["manifest"]) == snap["manifest_hash"], \
                f"{s['span_id']} manifest_hash 불일치"
            for e in snap["manifest"]:
                p = files_dir / e["path"]
                assert p.is_file(), f"{s['span_id']} 복사본 누락 {e['path']}"
                assert sha256_file(p) == e["sha256"], f"{s['span_id']} 해시 불일치 {e['path']}"
                assert p.stat().st_size == e["size"]
            # manifest.json 파일도 존재
            assert (Path(snap["dir"]) / "manifest.json").is_file()
        mid = Path(spans["transform"]["snapshot"]["files_dir"]) / "mid.txt"
        assert mid.read_text(encoding="utf-8") == "ALPHA\nBETA\n"
        return "전 스팬 manifest 재계산·복사본 해시 일치"
    check("V2", v2)

    # ================= V3 =================
    def v3():
        # 포크 작업 디렉터리는 훼손본이 아니라 s002 스냅샷에서 복원돼야 한다
        assert (work_fork / "input.txt").read_text(encoding="utf-8") == "alpha\nbeta\n", \
            "삭제했던 input.txt가 스냅샷에서 복원되지 않음"
        assert (work_fork / "mid.txt").read_text(encoding="utf-8") == "ALPHA\nBETA\n", \
            "훼손된 mid.txt가 아니라 스냅샷 mid.txt여야 함"
        assert not (work_fork / "junk.txt").exists(), "훼손 후 추가한 junk.txt가 포크에 섞임"
        # 복원된 mid로 재실행된 결과에 CORRUPTED가 없어야 한다
        result = (work_fork / "result.txt").read_text(encoding="utf-8")
        assert "CORRUPTED" not in result and result == "ALPHA\nBETA\nsuffix=v2\n", result
        assert fork["restore"]["restore_ok"] is True, fork["restore"]
        return "훼손 무시·스냅샷 상태로 복원해 재실행됨"
    check("V3", v3)

    # ================= V4 =================
    def v4():
        assert sha256_file(orig_run_path) == orig_run_bytes_hash, \
            "포크 후 원본 run.json이 변경됨"
        orig_after = json.loads(orig_run_path.read_text(encoding="utf-8"))
        after_hashes = {s["span_id"]: s["snapshot"]["manifest_hash"]
                        for s in orig_after["spans"]}
        assert after_hashes == orig_snap_hashes, "원본 스냅샷 해시가 변경됨"
        assert orig_after["status"] == "ok" and len(orig_after["spans"]) == 5
        # 원본 스냅샷 복사본 내용도 그대로
        mid = Path(spans["transform"]["snapshot"]["files_dir"]) / "mid.txt"
        assert mid.read_text(encoding="utf-8") == "ALPHA\nBETA\n"
        return "원본 run.json 바이트·스냅샷 해시 불변"
    check("V4", v4)

    # ================= V5 =================
    def v5():
        assert fspans["prepare"]["inherited"] is True
        assert fspans["transform"]["inherited"] is True
        for sid in ("produce", "notify", "finalize"):
            assert fspans[sid]["inherited"] is False, sid
        # 카운터 증명: 접두 단계가 재실행됐다면 2줄이 됐을 것
        c1 = (work_fork / "counter_step1.txt").read_text(encoding="utf-8")
        c2 = (work_fork / "counter_step2.txt").read_text(encoding="utf-8")
        c3 = (work_fork / "counter_step3.txt").read_text(encoding="utf-8")
        assert c1 == "run\n", f"step1 재실행됨: {c1!r}"
        assert c2 == "run\n", f"step2 재실행됨: {c2!r}"
        assert c3 == "run\n", f"step3은 포크에서 1회 실행돼야 함: {c3!r}"
        return "상속 표시 + 카운터 1회로 이후 단계만 재실행 증명"
    check("V5", v5)

    # ================= V6 =================
    def v6():
        n = fspans["notify"]
        assert n["status"] == "skipped_side_effect", n["status"]
        assert n["exit_code"] is None and n["side_effect"] is True
        assert not (work_fork / "external_marker.txt").exists(), \
            "side_effect 단계가 포크에서 실행됨"
        assert not (work_fork / "external_counter.txt").exists()
        # 원본에서는 실행됐어야 한다
        assert spans["notify"]["status"] == "ok"
        assert (Path(spans["notify"]["snapshot"]["files_dir"]) / "external_marker.txt").is_file()
        # 리포트 명시
        assert "s004-notify" in compare["side_effect_notes"]["b_skipped_side_effect"]
        assert "s004-notify" in report_text and "side_effect" in report_text
        assert "s004-notify" in fork["skipped_side_effect_spans"]
        return "notify 제외·미실행·리포트 명시 확인"
    check("V6", v6)

    # ================= V7 =================
    def v7():
        fa = compare["final_artifacts"]
        assert set(fa["modified"]) == {"result.txt", "final.txt"}, fa["modified"]
        assert compare["identical_artifacts"] is False
        d = fa["diffs"]["result.txt"]
        assert "-suffix=v1" in d and "+suffix=v2" in d, d
        assert "suffix=v2" in report_text, "Markdown 리포트에 diff 없음"
        # 스팬별 비교에서도 produce 이후 스냅샷이 달라야 한다
        rows = {r["step_id"]: r for r in compare["span_comparison"]}
        assert rows["prepare"]["snapshot_same"] is True
        assert rows["transform"]["snapshot_same"] is True
        assert rows["produce"]["snapshot_same"] is False
        return "변경 2개 탐지 + unified diff(-v1/+v2) 확인"
    check("V7", v7)

    # ================= V8 =================
    def v8():
        fa = compare["final_artifacts"]
        assert set(fa["added"]) == {"fork_only.txt"}, fa["added"]
        assert set(fa["removed"]) == {"to_delete.txt", "external_marker.txt",
                                       "external_counter.txt"}, fa["removed"]
        assert set(fa["unchanged"]) == {"input.txt", "mid.txt", "counter_step1.txt",
                                         "counter_step2.txt", "counter_step3.txt"}, fa["unchanged"]
        assert (work_fork / "fork_only.txt").is_file()
        assert not (work_fork / "to_delete.txt").exists()
        return "추가 1·삭제 3·동일 5 정확히 탐지"
    check("V8", v8)

    # ================= V9 =================
    def v9():
        assert failrun["status"] == "failed", failrun["status"]
        assert [s["step_id"] for s in failrun["spans"]] == ["ok1", "boom"], \
            [s["step_id"] for s in failrun["spans"]]
        boom = failrun["spans"][1]
        assert boom["exit_code"] == 3 and boom["status"] == "failed", boom
        assert not (work_fail / "never.txt").exists(), "실패 후 단계가 실행됨"
        assert (work_fail / "boom.txt").is_file()
        # 실패 스팬도 스냅샷이 남아야 한다
        assert Path(boom["snapshot"]["files_dir"]).is_dir()
        assert any(e["path"] == "boom.txt" for e in boom["snapshot"]["manifest"])
        return "종료 코드 3 기록·이후 단계 중단·실패 스냅샷 보존"
    check("V9", v9)

    # ================= V10 =================
    def v10():
        assert fork["parent_run_id"] == "orig1"
        assert fork["fork_from_span"] == "s002-transform"
        assert fork["kind"] == "fork"
        indices = [s["index"] for s in fork["spans"]]
        assert indices == [0, 1, 2, 3, 4], indices
        epochs = [s["started_epoch"] for s in fork["spans"]]
        assert epochs == sorted(epochs), f"시각 단조성 위반 {epochs}"
        for s in fork["spans"]:
            assert s["started_epoch"] <= s["ended_epoch"]
        # 복원 해시 = 원본 s002 스냅샷 해시
        assert fork["restore"]["expected_manifest_hash"] == \
            spans["transform"]["snapshot"]["manifest_hash"]
        assert fork["restore"]["manifest_hash"] == \
            spans["transform"]["snapshot"]["manifest_hash"]
        assert fork["restore"]["restored_from"] == "s002-transform"
        # list CLI도 동작해야 한다
        p = run_cli("list", "--store", str(store))
        assert "orig1" in p.stdout and "fork1" in p.stdout and "fail1" in p.stdout
        return "계보·인덱스·시각 단조성·복원 해시 일치"
    check("V10", v10)

    # ---- 결과 출력 ----
    print("\n=== 크로노포크 복합 검사 결과 ===")
    passed = 0
    for var, name in VARIABLES:
        ok, detail = RESULTS.get(var, (False, "미실행"))
        passed += 1 if ok else 0
        print(f"  {'PASS' if ok else 'FAIL'} {var} {name}" + (f" — {detail}" if detail else ""))
    print(f"=== {passed}/10 통과 ===")
    print(f"[test] 산출물 위치: {tmp} (store={store})")
    print(f"[test] 비교 리포트: {report_md}")
    return 0 if passed == 10 else 1


if __name__ == "__main__":
    sys.exit(main())
