#!/usr/bin/env python3
"""
test_composite.py — 임무 리허설 게이트 강화 검수 (복합 문제 10변수)

10가지 변수를 하나의 복합 시나리오로 엮어 한 번에 전부 검증한다.
하나라도 실패하면 전체 실패 → 기능 강화 후 전체 재검사.

변수:
  V1 샌드박스 격리: 드라이런 후 원본 해시 불변
  V2 베이스 드라이런: 전 단계 통과 + 산출물 기록
  V3 프리모템 도출: 단계별 항목 + mission_gate 유형 항목 병합
  V4 교란 missing_input: 참조 단계 실패 기록 + 후속 skipped
  V5 교란 readonly: 쓰기 실패가 우아하게 기록
  V6 교란 network_offline: http_get 실패 + run 프록시 실패
  V7 경로 탈출 차단: ../escape 쓰기 차단, 외부 파일 미생성
  V8 하네스 문서: 체크리스트·중단 조건·복구 절차 섹션 존재
  V9 실패 전파 규칙: critical 중단 / non-critical 계속
  V10 CLI 종단: 종료 코드·JSON 리포트 스키마·잘못된 임무 거부
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import rehearsal_gate as rg  # noqa: E402

RESULTS = []


def check(vid, name, cond, detail=""):
    RESULTS.append((vid, name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'} {vid} {name}" + (f" — {detail}" if detail else ""))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build_workspace(root: Path):
    (root / "input.txt").write_text("루루 원정대 리허설 입력\n", encoding="utf-8")
    (root / "transform.py").write_text(
        "import pathlib\npathlib.Path('result.txt').write_text("
        "pathlib.Path('copied.txt').read_text(encoding='utf-8').upper(), encoding='utf-8')\n",
        encoding="utf-8")
    (root / "netcheck.py").write_text(
        "import urllib.request\n"
        "print(urllib.request.urlopen('http://127.0.0.1:9/', timeout=3).status)\n",
        encoding="utf-8")
    mission = {
        "name": "복합 검사 임무", "type": "code",
        "inputs": ["input.txt", "transform.py", "netcheck.py"],
        "steps": [
            {"id": "s1_read", "action": "read", "path": "input.txt", "expect_contains": "리허설"},
            {"id": "s2_copy", "action": "copy", "src": "input.txt", "dst": "copied.txt"},
            {"id": "s3_run", "action": "run", "command": ["python3", "transform.py"], "produces": ["result.txt"]},
            {"id": "s4_write", "action": "write", "path": "out/summary.md", "content": "# 요약\n"},
            {"id": "s5_assert", "action": "assert_exists", "path": "result.txt"},
        ],
    }
    mp = root / "mission.json"
    mp.write_text(json.dumps(mission, ensure_ascii=False, indent=2), encoding="utf-8")
    return mp, mission


def main():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        mp, mission = build_workspace(root)
        orig_hashes = {f: sha(root / f) for f in ["input.txt", "transform.py", "netcheck.py"]}

        m = rg.load_mission(mp)
        report = rg.run_rehearsal(m, [("missing_input", "input.txt"), ("readonly", "out"),
                                      ("network_offline", None), ("corrupt_input", "input.txt")])

        # V1 격리
        after = {f: sha(root / f) for f in orig_hashes}
        check("V1", "샌드박스 격리·원본 불변",
              report["originals_intact"] and after == orig_hashes and not (root / "result.txt").exists(),
              f"originals_intact={report['originals_intact']}")

        # V2 베이스 드라이런
        base = report["runs"][0]
        check("V2", "베이스 드라이런 전 단계 통과+산출물",
              base["passed"] and all(s["status"] == "passed" for s in base["steps"])
              and "result.txt" in base["artifacts"] and "out/summary.md" in base["artifacts"],
              f"artifacts={sorted(base['artifacts'])}")

        # V3 프리모템
        pm = report["premortem"]
        scopes = " ".join(i["scope"] for i in pm)
        check("V3", "프리모템 도출(단계별+유형 게이트)",
              len(pm) >= 10 and "s1_read" in scopes and "임무 유형 게이트(code)" in scopes
              and any(i["id"] == "gate_code_run" for i in pm),
              f"items={len(pm)}")

        # V4 missing_input
        r_miss = next(r for r in report["runs"] if r["label"] == "perturb:missing_input")
        st = {s["id"]: s["status"] for s in r_miss["steps"]}
        check("V4", "교란 missing_input 실패 전파",
              st["s1_read"] == "failed" and st["s2_copy"] == "skipped" and r_miss["graceful"],
              str(st))

        # V5 readonly: out 디렉터리 읽기 전용 → s4_write 실패
        r_ro = next(r for r in report["runs"] if r["label"] == "perturb:readonly")
        st = {s["id"]: s["status"] for s in r_ro["steps"]}
        check("V5", "교란 readonly 쓰기 실패 기록",
              st["s4_write"] == "failed" and r_ro["graceful"], str(st))

        # V6 network: http_get 임무 + run 프록시
        net_mission = {"name": "네트워크 임무", "inputs": ["netcheck.py"], "steps": [
            {"id": "n1_http", "action": "http_get", "url": "http://127.0.0.1:9/x", "save_to": "dl.bin"},
        ]}
        nmp = root / "net_mission.json"
        nmp.write_text(json.dumps(net_mission, ensure_ascii=False), encoding="utf-8")
        nrep = rg.run_rehearsal(rg.load_mission(nmp), [("network_offline", None)])
        n_off = nrep["runs"][1]["steps"][0]
        run_mission = {"name": "run 네트워크", "inputs": ["netcheck.py"], "steps": [
            {"id": "n1_run", "action": "run", "command": ["python3", "netcheck.py"]}]}
        rmp = root / "run_net.json"
        rmp.write_text(json.dumps(run_mission, ensure_ascii=False), encoding="utf-8")
        rrep = rg.run_rehearsal(rg.load_mission(rmp), [("network_offline", None)])
        check("V6", "교란 network_offline (http_get+run)",
              n_off["status"] == "failed" and "네트워크 단절" in n_off["detail"]
              and rrep["runs"][1]["steps"][0]["status"] == "failed",
              f"http={n_off['detail'][:40]} run={rrep['runs'][1]['steps'][0]['status']}")

        # V7 경로 탈출
        esc = {"name": "탈출 임무", "steps": [
            {"id": "e1", "action": "write", "path": "../escape.txt", "content": "x"}]}
        emp = root / "esc.json"
        emp.write_text(json.dumps(esc, ensure_ascii=False), encoding="utf-8")
        erep = rg.run_rehearsal(rg.load_mission(emp), [])
        check("V7", "경로 탈출 차단",
              erep["runs"][0]["steps"][0]["status"] == "failed"
              and "경로 탈출" in erep["runs"][0]["steps"][0]["detail"]
              and not (root.parent / "escape.txt").exists() and erep["verdict"] == "FAIL",
              erep["runs"][0]["steps"][0]["detail"][:60])

        # V8 하네스 문서
        harness = rg.build_harness(m, report)
        check("V8", "하네스 문서 섹션 완비",
              all(k in harness for k in ["단계 체크리스트", "중단 조건", "복구 절차", "프리모템", "교란 시나리오", "리허설 결과"]),
              f"len={len(harness)}")

        # V9 critical/non-critical 전파
        prop = {"name": "전파 임무", "inputs": ["input.txt"], "steps": [
            {"id": "p1", "action": "read", "path": "nope.txt", "critical": False},
            {"id": "p2", "action": "write", "path": "ok.txt", "content": "ok"},
            {"id": "p3", "action": "read", "path": "nope2.txt", "critical": True},
            {"id": "p4", "action": "write", "path": "never.txt", "content": "x"},
        ]}
        pmp = root / "prop.json"
        pmp.write_text(json.dumps(prop, ensure_ascii=False), encoding="utf-8")
        prep = rg.run_rehearsal(rg.load_mission(pmp), [])
        st = {s["id"]: s["status"] for s in prep["runs"][0]["steps"]}
        check("V9", "critical 중단·non-critical 계속",
              st == {"p1": "failed", "p2": "passed", "p3": "failed", "p4": "skipped"}, str(st))

        # V10 CLI 종단
        cli = [sys.executable, str(HERE / "rehearsal_gate.py")]
        r1 = subprocess.run(cli + ["run", str(mp), "--perturb", "missing_input",
                                   "--out", str(root / "rep.json"), "--harness", str(root / "h.md")],
                            capture_output=True, text=True)
        rep_json = json.loads((root / "rep.json").read_text(encoding="utf-8")) if (root / "rep.json").exists() else {}
        bad = root / "bad.json"
        bad.write_text(json.dumps({"name": "x", "steps": [{"id": "a", "action": "fly"}]}), encoding="utf-8")
        r2 = subprocess.run(cli + ["validate", str(bad)], capture_output=True, text=True)
        r3 = subprocess.run(cli + ["validate", str(mp)], capture_output=True, text=True)
        check("V10", "CLI 종료 코드·리포트 스키마·불량 임무 거부",
              r1.returncode == 0 and rep_json.get("verdict") == "PASS"
              and set(rep_json) >= {"mission", "runs", "premortem", "originals_intact", "verdict"}
              and (root / "h.md").exists() and r2.returncode == 1 and r3.returncode == 0,
              f"run={r1.returncode} bad={r2.returncode} ok={r3.returncode}")

    passed = sum(1 for _, _, ok, _ in RESULTS if ok)
    print(f"\n복합 검사: {passed}/10 통과")
    if passed == 10:
        print("ALL PASS — 강화 검수 통과")
        return 0
    print("FAIL — 기능 강화 후 전체 재검사 필요")
    return 1


if __name__ == "__main__":
    sys.exit(main())
