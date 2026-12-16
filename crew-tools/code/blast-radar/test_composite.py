#!/usr/bin/env python3
"""test_composite.py — 블래스트 레이더 강화 검수 프로토콜.

테스트 변수 10가지를 하나의 복합 문제(픽스처 코드베이스 + 변경 케이스)로 만들어
한 번의 실행으로 전부 검증한다. 하나라도 놓치면 불가(종료 코드 1)이며,
기능을 강화한 뒤 전체를 다시 검사한다.

- 픽스처는 실행 시 tests/fixtures/app 아래에 결정적으로 생성된다.
- 실행 산출물(리포트·요약)은 tests/out_composite/ 아래에 남는다.

사용법:
  cd ~/workspace/crew-tools/code/blast-radar
  python3 test_composite.py

변수 목록
  B1  import 그래프 정확성 (직접 import 역방향 탐지)
  B2  전이 의존성 (core→mid→top 체인, 깊이 2까지 영향 전파)
  B3  함수 호출 지점 탐지 (from-import 별칭 + 모듈 속성 호출 + 메서드 호출)
  B4  순환 import 안전성 (무한루프 없이 종료, 양방향 영향)
  B5  문법 오류 파일 내성 (깨진 파일이 있어도 스캔 계속 + 오류 기록)
  B6  위험 점수 변별 (허브 > 리프, 시그니처 변경 가중, 커버리지 공백 가중)
  B7  그림자 실행 정상 변경 통과 (관련 테스트 PASS + 원본 해시 불변)
  B8  그림자 실행 파괴 변경 탐지 (테스트 FAIL 탐지 + 원본 해시 불변)
  B9  그림자 문법 파괴 탐지 (code_gate 연동 문법 FAIL + 원본 불변 + 리포트 유지)
  B10 리포트 완전성 + 관련 테스트 선별 + 오류 처리 (diff 포함, 무관 테스트 제외,
      없는 함수/파일/교체 문자열은 종료 코드 2)
"""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
RADAR = BASE / "blast_radar.py"
FIX = BASE / "tests" / "fixtures"
APP = FIX / "app"
CHANGES = FIX / "changes"
OUT = BASE / "tests" / "out_composite"

RESULTS = []


def record(var_id, name, passed, detail):
    RESULTS.append({"id": var_id, "name": name, "passed": bool(passed),
                    "detail": detail})


# ---------------------------------------------------------------- fixtures
CORE = '''"""핵심 연산 모듈."""


def add(a, b):
    return a + b


def mul(a, b):
    return a * b


class Engine:
    def ignite(self, x):
        return x * 2
'''

CORE_PRESERVE = '''"""핵심 연산 모듈."""


def add(a, b):
    """두 수를 더한다 (동작 보존 리팩터링)."""
    result = a + b
    return result


def mul(a, b):
    return a * b


class Engine:
    def ignite(self, x):
        return x * 2
'''

CORE_BREAK = CORE.replace("return a + b", "return a - b")
CORE_SYNTAX = CORE.replace("def add(a, b):", "def add(a, b:")
CORE_SIG = CORE.replace("def add(a, b):\n    return a + b",
                        "def add(a, b, extra=0):\n    return a + b + extra")


def build_fixtures() -> None:
    (APP / "tests").mkdir(parents=True, exist_ok=True)
    CHANGES.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    files = {
        "core.py": CORE,
        "mid.py": '"""중간 모듈: 별칭 import로 core.add 호출."""\n'
                  "from core import add as plus\n\n\n"
                  "def compute(x):\n    return plus(x, 1)\n",
        "top.py": '"""최상위 모듈: 모듈 속성 호출."""\n'
                  "import mid\n\n\n"
                  "def main_val(x):\n    return mid.compute(x)\n",
        "user.py": '"""메서드 호출 모듈."""\n'
                   "from core import Engine\n\n\n"
                   "def go():\n    e = Engine()\n    return e.ignite(3)\n",
        "cycle_a.py": "import cycle_b\n\n\ndef fa():\n    return cycle_b.fb()\n",
        "cycle_b.py": "import cycle_a\n\n\ndef fb():\n    return 1\n",
        "hub.py": '"""허브 모듈: 다수가 import."""\n\n\n'
                  'def hub_fn():\n    return "hub"\n',
        "h1.py": "import hub\n\n\ndef h1():\n    return hub.hub_fn()\n",
        "h2.py": "import hub\n\n\ndef h2():\n    return hub.hub_fn()\n",
        "h3.py": "import hub\n\n\ndef h3():\n    return hub.hub_fn()\n",
        "leaf.py": '"""리프 모듈: 아무도 import하지 않음."""\n\n\n'
                   "def lonely():\n    return 42\n",
        "broken.py": '"""문법 오류 픽스처."""\n\n\ndef broken(:\n    print("x"\n',
        "tests/test_core.py": "import unittest\n\nimport core\n\n\n"
                              "class TestCore(unittest.TestCase):\n"
                              "    def test_add(self):\n"
                              "        self.assertEqual(core.add(1, 2), 3)\n\n"
                              "    def test_ignite(self):\n"
                              "        self.assertEqual(core.Engine().ignite(3), 6)\n\n\n"
                              'if __name__ == "__main__":\n    unittest.main()\n',
        "tests/test_mid.py": "import unittest\n\nfrom mid import compute\n\n\n"
                             "class TestMid(unittest.TestCase):\n"
                             "    def test_compute(self):\n"
                             "        self.assertEqual(compute(1), 2)\n\n\n"
                             'if __name__ == "__main__":\n    unittest.main()\n',
        "tests/test_unrelated.py": "import unittest\n\n\n"
                                   "class TestUnrelated(unittest.TestCase):\n"
                                   "    def test_arith(self):\n"
                                   "        self.assertEqual(1 + 1, 2)\n\n\n"
                                   'if __name__ == "__main__":\n    unittest.main()\n',
    }
    for rel, content in files.items():
        (APP / rel).write_text(content, encoding="utf-8")

    (CHANGES / "core_preserve.py").write_text(CORE_PRESERVE, encoding="utf-8")
    (CHANGES / "core_break.py").write_text(CORE_BREAK, encoding="utf-8")
    (CHANGES / "core_syntax.py").write_text(CORE_SYNTAX, encoding="utf-8")
    (CHANGES / "core_sig.py").write_text(CORE_SIG, encoding="utf-8")


# ---------------------------------------------------------------- helpers
def run_radar(argv, timeout=60):
    try:
        p = subprocess.run([sys.executable, str(RADAR), *argv],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return None, "", f"타임아웃 {timeout}s 초과"


def load_report(md_path: Path):
    jp = md_path.with_suffix(".json")
    if not jp.is_file():
        return None
    try:
        return json.loads(jp.read_text(encoding="utf-8"))
    except Exception:
        return None


def file_hash(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def analyze(target, report_name, *extra):
    md = OUT / report_name
    code, out, err = run_radar(
        ["analyze", "--root", str(APP), "--target", target,
         "--report", str(md), *extra])
    return code, load_report(md), err


# ---------------------------------------------------------------- tests
def run_all():
    core_path = APP / "core.py"
    hash_before = file_hash(core_path)

    # B5 먼저 스캔 (이후 변수들이 전제)
    scan_md = OUT / "scan_report.md"
    code, out, err = run_radar(["scan", "--root", str(APP),
                                "--report", str(scan_md)])
    rep = load_report(scan_md) or {}
    scan = rep.get("scan") or {}
    err_files = [e["file"] for e in scan.get("parse_errors", [])]
    record("B5", "문법 오류 파일 내성",
           code == 0 and "broken.py" in err_files
           and scan.get("files_scanned", 0) >= 15
           and scan.get("definitions", 0) > 0,
           f"종료={code}, 파일={scan.get('files_scanned')}, "
           f"파싱 오류={err_files}, 정의={scan.get('definitions')}")

    # B1/B2: core 분석
    code, rep, err = analyze("core.py", "core_report.md")
    imp = (rep or {}).get("impact") or {}
    direct = set(imp.get("direct_importers", []))
    record("B1", "import 그래프 정확성 (직접 import 역방향)",
           code == 0 and {"mid.py", "user.py"} <= direct,
           f"종료={code}, 직접 import={sorted(direct)}")
    depth = imp.get("importer_depth", {})
    record("B2", "전이 의존성 (깊이 2 전파)",
           "top.py" in imp.get("affected_files", [])
           and depth.get("top.py") == 2 and imp.get("max_depth", 0) >= 2,
           f"top 깊이={depth.get('top.py')}, 최대 깊이={imp.get('max_depth')}, "
           f"영향={imp.get('affected_files')}")

    # B3: 함수 단위 호출 지점
    _, rep_add, _ = analyze("core.py", "fn_add_report.md", "--function", "add")
    add_files = {c["file"] for c in (rep_add or {}).get("impact", {}).get("call_sites", [])}
    _, rep_ig, _ = analyze("core.py", "fn_ignite_report.md",
                           "--function", "Engine.ignite")
    ig_files = {c["file"] for c in (rep_ig or {}).get("impact", {}).get("call_sites", [])}
    _, rep_mc, _ = analyze("mid.py", "fn_compute_report.md",
                           "--function", "compute")
    mc_files = {c["file"] for c in (rep_mc or {}).get("impact", {}).get("call_sites", [])}
    record("B3", "함수 호출 지점 탐지 (별칭+속성+메서드)",
           "mid.py" in add_files and "user.py" in ig_files
           and "top.py" in mc_files,
           f"add 호출={sorted(add_files)}, ignite 호출={sorted(ig_files)}, "
           f"compute 호출={sorted(mc_files)}")

    # B4: 순환 import
    code, rep_cyc, err = analyze("cycle_b.py", "cycle_report.md")
    cyc_affected = (rep_cyc or {}).get("impact", {}).get("affected_files", [])
    record("B4", "순환 import 안전성",
           code == 0 and "cycle_a.py" in cyc_affected
           and "cycle_b.py" in cyc_affected,
           f"종료={code}, 영향={cyc_affected}")

    # B6: 위험 점수 변별
    _, rep_hub, _ = analyze("hub.py", "hub_report.md")
    _, rep_leaf, _ = analyze("leaf.py", "leaf_report.md")
    _, rep_sig, _ = analyze("core.py", "core_sig_report.md",
                            "--change-file", str(CHANGES / "core_sig.py"))
    hub_risk = (rep_hub or {}).get("risk") or {}
    leaf_risk = (rep_leaf or {}).get("risk") or {}
    core_risk = (rep or {}).get("risk") or {}
    sig_risk = (rep_sig or {}).get("risk") or {}
    sig_change = (rep_sig or {}).get("change") or {}
    record("B6", "위험 점수 변별 (허브>리프, 시그니처 가중)",
           hub_risk.get("score", 0) > leaf_risk.get("score", 0)
           and hub_risk.get("factors", {}).get("direct_importers_points", 0) >= 15
           and leaf_risk.get("factors", {}).get("coverage_gap_points") == 15
           and "add" in sig_change.get("signature_changed", [])
           and sig_risk.get("factors", {}).get("api_break_points", 0) >= 15
           and sig_risk.get("score", 0) > core_risk.get("score", 0),
           f"허브={hub_risk.get('score')}({hub_risk.get('level')}), "
           f"리프={leaf_risk.get('score')}({leaf_risk.get('level')}), "
           f"core={core_risk.get('score')}, core+시그니처={sig_risk.get('score')}, "
           f"시그니처 변경={sig_change.get('signature_changed')}")

    # B7: 그림자 정상 변경
    md7 = OUT / "shadow_preserve_report.md"
    code7, out7, err7 = run_radar(
        ["shadow", "--root", str(APP), "--target", "core.py",
         "--change-file", str(CHANGES / "core_preserve.py"),
         "--report", str(md7)])
    rep7 = load_report(md7) or {}
    sh7 = rep7.get("shadow") or {}
    t7 = sh7.get("tests") or {}
    record("B7", "그림자 실행 정상 변경 통과",
           code7 == 0 and sh7.get("ok") is True
           and t7.get("passed", 0) >= 2 and t7.get("failed", 0) == 0
           and sh7.get("original_intact") is True
           and file_hash(core_path) == hash_before,
           f"종료={code7}, 러너={t7.get('runner')}, 통과={t7.get('passed')}, "
           f"실패={t7.get('failed')}, 원본 무결성={sh7.get('original_intact')}")

    # B8: 그림자 파괴 변경
    md8 = OUT / "shadow_break_report.md"
    code8, out8, err8 = run_radar(
        ["shadow", "--root", str(APP), "--target", "core.py",
         "--change-file", str(CHANGES / "core_break.py"),
         "--report", str(md8)])
    rep8 = load_report(md8) or {}
    sh8 = rep8.get("shadow") or {}
    t8 = sh8.get("tests") or {}
    record("B8", "그림자 실행 파괴 변경 탐지",
           code8 == 1 and sh8.get("ok") is False
           and t8.get("failed", 0) >= 1
           and sh8.get("original_intact") is True
           and file_hash(core_path) == hash_before,
           f"종료={code8}, 통과={t8.get('passed')}, 실패={t8.get('failed')}, "
           f"원본 무결성={sh8.get('original_intact')}")

    # B9: 그림자 문법 파괴
    md9 = OUT / "shadow_syntax_report.md"
    code9, out9, err9 = run_radar(
        ["shadow", "--root", str(APP), "--target", "core.py",
         "--change-file", str(CHANGES / "core_syntax.py"),
         "--report", str(md9)])
    rep9 = load_report(md9) or {}
    sh9 = rep9.get("shadow") or {}
    syn9 = sh9.get("syntax") or {}
    record("B9", "그림자 문법 파괴 탐지 (code_gate 연동)",
           code9 == 1 and syn9.get("ok") is False
           and syn9.get("via") == "code_gate.py"
           and sh9.get("original_intact") is True
           and file_hash(core_path) == hash_before
           and md9.is_file(),
           f"종료={code9}, 문법 ok={syn9.get('ok')}, via={syn9.get('via')}, "
           f"원본 무결성={sh9.get('original_intact')}")

    # B10: 리포트 완전성 + 선별 + 오류 처리
    imp7 = rep7.get("impact") or {}
    related = set(imp7.get("related_tests", []))
    diff7 = (rep7.get("change") or {}).get("diff", "")
    md7_text = md7.read_text(encoding="utf-8") if md7.is_file() else ""
    factor_keys = set((rep7.get("risk") or {}).get("factors", {}))
    expected_factors = {"affected_files_points", "direct_importers_points",
                        "call_sites_points", "depth_points",
                        "change_scale_points", "coverage_gap_points",
                        "api_break_points"}
    code_fn, _, err_fn = run_radar(
        ["analyze", "--root", str(APP), "--target", "core.py",
         "--function", "no_such_fn", "--report", str(OUT / "err_fn.md")])
    code_file, _, err_file = run_radar(
        ["analyze", "--root", str(APP), "--target", "no_such.py",
         "--report", str(OUT / "err_file.md")])
    code_rep, _, err_rep = run_radar(
        ["shadow", "--root", str(APP), "--target", "core.py",
         "--replace", "존재하지 않는 문자열", "x",
         "--report", str(OUT / "err_replace.md")])
    record("B10", "리포트 완전성 + 테스트 선별 + 오류 처리",
           related == {"tests/test_core.py", "tests/test_mid.py"}
           and "동작 보존" in diff7
           and "그림자 실행" in md7_text and "위험 점수" in md7_text
           and expected_factors <= factor_keys
           and code_fn == 2 and code_file == 2 and code_rep == 2
           and file_hash(core_path) == hash_before,
           f"관련 테스트={sorted(related)}, diff에 변경 포함={'동작 보존' in diff7}, "
           f"오류 종료 코드: 함수={code_fn}, 파일={code_file}, 교체={code_rep}")


def main() -> int:
    build_fixtures()
    run_all()

    print("=" * 72)
    print("강화 검수 프로토콜 — 블래스트 레이더 복합 테스트 결과")
    print("=" * 72)
    order = ["B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9", "B10"]
    by_id = {r["id"]: r for r in RESULTS}
    for vid in order:
        r = by_id[vid]
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"  [{mark}] {r['id']:<4} {r['name']:<42} {r['detail']}")
    passed = sum(1 for r in RESULTS if r["passed"])
    total = len(RESULTS)
    verdict = "통과" if passed == total else "불가"
    print(f"\n최종 판정: {verdict} — 변수 {passed}/{total} 통과")
    summary = {"passed": passed, "total": total, "verdict": verdict,
               "results": [by_id[v] for v in order]}
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"요약: {OUT / 'summary.json'}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
