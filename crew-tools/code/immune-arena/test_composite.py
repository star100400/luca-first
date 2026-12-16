#!/usr/bin/env python3
"""test_composite.py — 면역 아레나 강화 검수 프로토콜.

테스트 변수 10가지를 하나의 복합 문제로 만들어 한 번의 실행으로 전부 검증한다.
하나라도 놓치면 불가(종료 코드 1)이며, 기능을 강화한 뒤 전체를 다시 검사한다.

변수 목록:
  V1  누락 import 치유 (NameError: json -> import 추가, 승격+백업+재실행 성공)
  V2  상대 경로 치유 (다른 cwd에서 실행 실패 -> 경로 고정 패치가 승리,
      빈 파일 생성 패치는 내용 검증에서 탈락)
  V3  인코딩 치유 (cp949 파일 -> UnicodeDecodeError, 잘못된 인코딩 후보 탈락)
  V4  없는 파일 치유 (config.json 없음 -> 기본값 생성 패치 승리,
      경로 고정만으로는 탈락)
  V5  없는 디렉터리 치유 (out/result.txt 쓰기 실패 -> 디렉터리 생성)
  V6  권한 오류 치유 (읽기 전용 파일 쓰기 -> PermissionError -> chmod 복구)
  V7  문법 오류 치유 (def 콜론 누락 -> SyntaxError -> 콜론 보정)
  V8  최소 변경 우선 (두 후보 모두 통과 시 더 작은 변경 승격)
  V9  항체 DB 재적용 (같은 서명 재발 시 DB에서 즉시 패치, hits 증가)
  V10 안전장치 (정상 스크립트 무패치 / 백업 불가 시 승격 차단·원본 보존 /
      code_gate 승격 전 검사 통과)

각 변수는 실제 고장 난 샘플 스크립트로 아레나를 실제로 돌리고, 패치 승격과
백업·재실행까지 확인한다. 실행 산출물은 tests/out_composite/ 아래에 남는다.

사용법:
  cd ~/workspace/crew-tools/code/immune-arena
  python3 test_composite.py
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
ARENA = BASE / "immune_arena.py"
CODE_GATE = BASE.parent / "code_gate.py"
OUT = BASE / "tests" / "out_composite"

RESULTS = []


def record(var_id, name, passed, detail):
    RESULTS.append({"id": var_id, "name": name, "passed": bool(passed),
                    "detail": detail})


def run_arena(script: Path, db: Path, cwd: Path | None = None,
              extra: list | None = None, report_name: str = "report.json"):
    report_path = script.parent / report_name
    argv = [sys.executable, str(ARENA), "heal", str(script),
            "--db", str(db), "--report", str(report_path)]
    if cwd is not None:
        argv += ["--cwd", str(cwd)]
    if extra:
        argv += extra
    p = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    report = None
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
    return p.returncode, p.stdout + p.stderr, report


def run_script(script: Path, cwd: Path | None = None):
    p = subprocess.run([sys.executable, str(script)], capture_output=True,
                       text=True, timeout=30, cwd=str(cwd) if cwd else None)
    return p.returncode, p.stdout, p.stderr


def fresh_dir(name: str) -> Path:
    d = OUT / name
    if d.exists():
        # 읽기 전용 파일이 있어도 지울 수 있게 권한 복구 후 삭제
        for root, dirs, files in os.walk(d):
            for f in files:
                try:
                    os.chmod(Path(root) / f, 0o644)
                except OSError:
                    pass
        shutil.rmtree(d)
    d.mkdir(parents=True)
    return d


def backups_of(script: Path):
    return sorted(script.parent.glob(script.name + ".bak.*"))


def check_healed(var_id, name, script, code, report, expect_type, cwd=None):
    """공통 치유 검증: 종료 0, 오류 분류 일치, 승격, 백업 존재, 재실행 성공."""
    problems = []
    if code != 0:
        problems.append(f"아레나 종료 코드 {code}")
    if report is None:
        problems.append("리포트 없음")
        record(var_id, name, False, "; ".join(problems))
        return None
    f = report.get("failure") or {}
    if f.get("error_type") != expect_type:
        problems.append(f"오류 분류 {f.get('error_type')} != {expect_type}")
    if not f.get("signature"):
        problems.append("오류 서명 없음")
    if not report.get("promoted"):
        problems.append("승격 안 됨")
    if not report.get("healed"):
        problems.append("healed 아님")
    bks = backups_of(script)
    if not bks:
        problems.append("백업 없음")
    elif report.get("backup_path") and not Path(report["backup_path"]).is_file():
        problems.append("리포트 백업 경로 실재 안 함")
    rc, out, err = run_script(script, cwd)
    if rc != 0:
        problems.append(f"승격 후 재실행 실패 (종료 {rc}): {err.strip()[-200:]}")
    record(var_id, name, not problems,
           "; ".join(problems) if problems else
           f"분류={f.get('error_type')}/{f.get('category')}, 서명={f.get('signature')}, "
           f"승격={(report.get('winner') or {}).get('rule_id')}, 백업 {len(bks)}개, 재실행 성공")
    return report


# ------------------------------------------------------------------- V1..V7
def test_v1(db):
    d = fresh_dir("v1_import")
    script = d / "needs_json.py"
    script.write_text(
        '"""json import 누락 샘플."""\n'
        "data = {'mode': 'arena', 'n': 7}\n"
        "print(json.dumps(data))\n", encoding="utf-8")
    code, out, report = run_arena(script, db)
    rep = check_healed("V1", "누락 import 치유 (NameError: json)",
                       script, code, report, "NameError")
    if rep and rep.get("healed"):
        src = script.read_text(encoding="utf-8")
        if "import json" not in src:
            RESULTS[-1]["passed"] = False
            RESULTS[-1]["detail"] += "; import json 없음"


def test_v2(db):
    d = fresh_dir("v2_relpath")
    elsewhere = fresh_dir("v2_elsewhere")
    (d / "data.txt").write_text("SECRET-42\n", encoding="utf-8")
    script = d / "reader.py"
    script.write_text(
        '"""상대 경로로 data.txt를 읽는 샘플."""\n'
        "text = open('data.txt', encoding='utf-8').read().strip()\n"
        "assert text == 'SECRET-42', f'내용 불일치: {text!r}'\n"
        "print('읽기 성공:', text)\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=elsewhere)
    rep = check_healed("V2", "상대 경로 치유 (경로 고정 승리, 빈 파일 생성 탈락)",
                       script, code, report, "FileNotFoundError", cwd=elsewhere)
    if rep:
        winner_rule = (rep.get("winner") or {}).get("rule_id")
        r4 = [c for c in rep["candidates"] if c["rule_id"] == "R4"]
        problems = []
        if winner_rule != "R2":
            problems.append(f"승격 규칙 {winner_rule} != R2")
        if r4 and r4[0]["passed"]:
            problems.append("R4(빈 파일 생성)가 잘못 통과함")
        if problems:
            RESULTS[-1]["passed"] = False
            RESULTS[-1]["detail"] += "; " + "; ".join(problems)


def test_v3(db):
    d = fresh_dir("v3_encoding")
    (d / "msg.txt").write_bytes("안녕 아레나 OK\n".encode("cp949"))
    script = d / "read_msg.py"
    script.write_text(
        '"""인코딩 지정 없이 파일을 읽는 샘플."""\n'
        "text = open('msg.txt').read()\n"
        "assert 'OK' in text, 'OK 마커 없음'\n"
        "print('읽기 성공:', text.strip())\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    rep = check_healed("V3", "인코딩 치유 (UnicodeDecodeError)",
                       script, code, report, "UnicodeDecodeError", cwd=d)
    if rep:
        r3 = [c for c in rep["candidates"] if c["rule_id"] == "R3"]
        sig = [c for c in r3 if c["params"].get("encoding") == "utf-8-sig"]
        if sig and sig[0]["passed"]:
            RESULTS[-1]["passed"] = False
            RESULTS[-1]["detail"] += "; utf-8-sig 후보가 잘못 통과함"


def test_v4(db):
    d = fresh_dir("v4_missing_file")
    script = d / "load_config.py"
    script.write_text(
        '"""없는 config.json을 읽는 샘플."""\n'
        "import json\n"
        "cfg = json.load(open('config.json', encoding='utf-8'))\n"
        "print('mode =', cfg.get('mode', 'default'))\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    rep = check_healed("V4", "없는 파일 치유 (기본값 생성 승리)",
                       script, code, report, "FileNotFoundError", cwd=d)
    if rep:
        winner_rule = (rep.get("winner") or {}).get("rule_id")
        r2 = [c for c in rep["candidates"] if c["rule_id"] == "R2"]
        problems = []
        if winner_rule != "R4":
            problems.append(f"승격 규칙 {winner_rule} != R4")
        if r2 and r2[0]["passed"]:
            problems.append("R2(경로 고정만)가 잘못 통과함")
        if problems:
            RESULTS[-1]["passed"] = False
            RESULTS[-1]["detail"] += "; " + "; ".join(problems)


def test_v5(db):
    d = fresh_dir("v5_missing_dir")
    script = d / "write_out.py"
    script.write_text(
        '"""없는 out/ 디렉터리에 쓰는 샘플."""\n'
        "with open('out/result.txt', 'w', encoding='utf-8') as f:\n"
        "    f.write('done\\n')\n"
        "print('쓰기 성공')\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    check_healed("V5", "없는 디렉터리 치유 (mkdir 보정)",
                 script, code, report, "FileNotFoundError", cwd=d)


def test_v6(db):
    d = fresh_dir("v6_permission")
    target = d / "result.txt"
    target.write_text("old\n", encoding="utf-8")
    os.chmod(target, 0o444)
    script = d / "overwrite.py"
    script.write_text(
        '"""읽기 전용 파일을 덮어쓰는 샘플."""\n'
        "with open('result.txt', 'w', encoding='utf-8') as f:\n"
        "    f.write('new\\n')\n"
        "print('덮어쓰기 성공')\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    check_healed("V6", "권한 오류 치유 (PermissionError -> chmod)",
                 script, code, report, "PermissionError", cwd=d)
    try:
        os.chmod(target, 0o644)
    except OSError:
        pass


def test_v7(db):
    d = fresh_dir("v7_syntax")
    script = d / "broken_def.py"
    script.write_text(
        '"""콜론 누락 문법 오류 샘플."""\n'
        "def main()\n"
        "    print('문법 복구 성공')\n"
        "\n"
        "main()\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    check_healed("V7", "문법 오류 치유 (SyntaxError 콜론 보정)",
                 script, code, report, "SyntaxError", cwd=d)


# ------------------------------------------------------------------- V8..V10
def test_v8(db):
    d = fresh_dir("v8_smallest")
    script = d / "needs_os.py"
    script.write_text(
        '"""os import 누락 샘플 (최소 변경 검증용)."""\n'
        "print('cwd 이름:', os.path.basename(os.getcwd()))\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    problems = []
    if code != 0 or not report or not report.get("healed"):
        problems.append(f"치유 실패 (종료 {code})")
        record("V8", "최소 변경 우선 승격", False, "; ".join(problems))
        return
    passed = [c for c in report["candidates"] if c["passed"]]
    winner = report["winner"]
    if len(passed) < 2:
        problems.append(f"통과 후보 {len(passed)}개 (2개 이상 필요)")
    smallest = min(passed, key=lambda c: (c["diff_lines"], c["diff_chars"]))
    if (winner["diff_lines"], winner["diff_chars"]) != (smallest["diff_lines"], smallest["diff_chars"]):
        problems.append("승격 후보가 최소 변경이 아님")
    src = script.read_text(encoding="utf-8")
    if "immune-arena:verbose" in src:
        problems.append("상세 변형(큰 변경)이 승격됨")
    if "import os" not in src:
        problems.append("import os 없음")
    record("V8", "최소 변경 우선 승격", not problems,
           "; ".join(problems) if problems else
           f"통과 후보 {len(passed)}개 중 최소 변경 {winner['diff_lines']}줄/"
           f"{winner['diff_chars']}자 승격 (상세 변형 탈락)")


def test_v9(db):
    # V1에서 NameError:json 항체가 저장됐어야 한다
    problems = []
    db_data = json.loads(db.read_text(encoding="utf-8")) if db.is_file() else {"entries": {}}
    entry = db_data["entries"].get("NameError:json")
    if entry is None:
        record("V9", "항체 DB 재적용", False, "V1 항체(NameError:json)가 DB에 없음")
        return
    d = fresh_dir("v9_antibody")
    script = d / "another_json.py"
    script.write_text(
        '"""다른 파일이지만 같은 NameError:json 패턴."""\n'
        "payload = json.loads('{\"a\": 1}')\n"
        "print('파싱 성공:', payload['a'])\n", encoding="utf-8")
    code, out, report = run_arena(script, db, cwd=d)
    if code != 0 or not report or not report.get("healed"):
        problems.append(f"항체 재적용 치유 실패 (종료 {code})")
    else:
        if not report.get("antibody_hit"):
            problems.append("antibody_hit 아님")
        winner = report.get("winner") or {}
        if winner.get("source_kind") != "antibody":
            problems.append(f"승격 출처 {winner.get('source_kind')} != antibody")
        if len(report["candidates"]) != 1:
            problems.append(f"빠른 경로 후보 {len(report['candidates'])}개 (1개 기대)")
        rc, sout, serr = run_script(script, d)
        if rc != 0:
            problems.append("재적용 후 재실행 실패")
    db_after = json.loads(db.read_text(encoding="utf-8"))
    hits = db_after["entries"]["NameError:json"].get("hits", 0)
    if hits < 1:
        problems.append(f"항체 hits {hits} (1 이상 기대)")
    record("V9", "항체 DB 재적용 (같은 서명 즉시 패치)", not problems,
           "; ".join(problems) if problems else
           f"서명 NameError:json 항체 적중, 빠른 경로 1개 후보로 승격, hits={hits}")


def test_v10(db):
    problems = []
    details = []
    # (a) 정상 스크립트: 무패치, 백업 없음, 종료 0
    d = fresh_dir("v10_healthy")
    ok_script = d / "healthy.py"
    ok_script.write_text('"""정상 스크립트."""\nprint("정상 동작")\n', encoding="utf-8")
    before = ok_script.read_text(encoding="utf-8")
    code, out, report = run_arena(ok_script, db, cwd=d)
    if code != 0:
        problems.append(f"(a) 정상 스크립트 종료 {code}")
    if not report or not report.get("healthy"):
        problems.append("(a) healthy 판정 아님")
    if report and report.get("promoted"):
        problems.append("(a) 정상 스크립트에 패치 승격됨")
    if backups_of(ok_script):
        problems.append("(a) 정상 스크립트에 백업 생성됨")
    if ok_script.read_text(encoding="utf-8") != before:
        problems.append("(a) 정상 스크립트 원본 변경됨")
    details.append("(a) 정상 무패치")

    # (b) 백업 불가: 승격 차단, 원본 보존, 종료 3
    d2 = fresh_dir("v10_backup_block")
    broken = d2 / "needs_re.py"
    broken.write_text(
        '"""re import 누락 샘플 (백업 차단 검증용)."""\n'
        "print(re.findall(r'\\d+', 'a1b22'))\n", encoding="utf-8")
    original = broken.read_text(encoding="utf-8")
    blocker = d2 / "blocker_file"
    blocker.write_text("파일이라 디렉터리를 만들 수 없음\n", encoding="utf-8")
    code, out, report = run_arena(broken, db, cwd=d2,
                                  extra=["--backup-dir", str(blocker / "sub")],
                                  report_name="report_block.json")
    if code != 3:
        problems.append(f"(b) 승격 차단 종료 코드 {code} != 3")
    if not report or not report.get("promotion_blocked"):
        problems.append("(b) promotion_blocked 아님")
    if report and report.get("promoted"):
        problems.append("(b) 백업 없이 승격됨")
    if broken.read_text(encoding="utf-8") != original:
        problems.append("(b) 차단됐는데 원본이 변경됨")
    details.append("(b) 백업 불가 시 승격 차단·원본 보존")

    # (c) code_gate 연동: 승격 리포트의 게이트 통과 + 승격본 직접 게이트 검사
    v1_report = json.loads((OUT / "v1_import" / "report.json").read_text(encoding="utf-8"))
    gate = v1_report.get("gate") or {}
    if not gate.get("ran"):
        problems.append("(c) code_gate 검사가 실행되지 않음")
    elif not gate.get("passed"):
        problems.append("(c) code_gate 검사가 통과하지 않음")
    promoted = OUT / "v1_import" / "needs_json.py"
    gate_report = OUT / "v10_gate_report.md"
    p = subprocess.run([sys.executable, str(CODE_GATE), str(promoted),
                        "--run", "--report", str(gate_report)],
                       capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        problems.append(f"(c) 승격본 code_gate 직접 검사 실패 (종료 {p.returncode})")
    details.append("(c) code_gate 승격 전 검사 통과")

    record("V10", "안전장치 (정상 무패치/백업 필수/code_gate)", not problems,
           "; ".join(problems) if problems else ", ".join(details))


# ------------------------------------------------------------------- main
def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    db = OUT / "antibody_db.json"
    if db.exists():
        db.unlink()

    test_v1(db)
    test_v2(db)
    test_v3(db)
    test_v4(db)
    test_v5(db)
    test_v6(db)
    test_v7(db)
    test_v8(db)
    test_v9(db)
    test_v10(db)

    print("=" * 72)
    print("면역 아레나 강화 검수 프로토콜 — 복합 테스트 결과")
    print("=" * 72)
    for r in RESULTS:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"  [{mark}] {r['id']:<4} {r['name']:<42} {r['detail']}")
    passed = sum(1 for r in RESULTS if r["passed"])
    total = len(RESULTS)
    verdict = "통과" if passed == total else "불가"
    print(f"\n최종 판정: {verdict} — 변수 {passed}/{total} 통과")
    summary = {"passed": passed, "total": total, "verdict": verdict,
               "results": RESULTS}
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"요약: {OUT / 'summary.json'}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
