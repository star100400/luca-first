#!/usr/bin/env python3
"""기억 충돌 재판소 강화 검수 — 복합 테스트 (변수 10종 단일 복합 문제).

강화 검수 프로토콜: 테스트 변수 10가지를 하나의 복합 문제(파일 3개에
결함을 섞은 픽스처)로 만들어 한 번의 스캔으로 전부 걸러내야 통과한다.
하나라도 실패하면 기능을 강화하고 전체 재검사한다. 실제 MEMORY.md·
roster.md는 읽기 전용 스모크로만 사용하고, 판결·판례는 임시 디렉터리에만 쓴다.

변수:
  V1 수치 충돌 탐지          V6 역사적 서술 오탐 방지
  V2 날짜 충돌 탐지          V7 사건 파일·주장 구조 품질
  V3 표기 차이 오탐 방지     V8 판결·판례 재사용
  V4 상태 충돌 탐지          V9 changelog 생성 (왜·행동 변화·스캔 차이)
  V5 식별자 충돌 탐지        V10 깨진 입력·빈 입력·무효 값 처리

실행: python3 test_composite.py   (종료 코드 0=전 변수 통과, 1=실패)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
COURT = HERE / "court.py"
PY = sys.executable
HOME = Path.home()

RESULTS: list[tuple[str, bool, str]] = []


def record(var: str, ok: bool, detail: str) -> None:
    RESULTS.append((var, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {var}: {detail}")


def run_cli(*args: str) -> tuple[int, str]:
    p = subprocess.run([PY, str(COURT), *args], capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


DEPT_NAMES = {
    "정보탐색부": ["테오", "라온", "다온", "세온", "지온", "가온", "한결", "유나", "도윤", "서아"],
    "코드 작성부": ["미로", "재인", "시우", "연우", "하준", "단우", "준서", "이안", "현우", "지호"],
    "디자인·영상부": ["비비", "루나", "하늘", "민서", "지민", "채원", "동현", "수아", "건우", "예린"],
    "기록·문서부": ["해온", "온유", "지아", "태민", "소율", "다은", "준혁", "아린", "경민", "혜원"],
    "음악·콘텐츠부": ["리라", "가율", "선우", "해린", "정민", "보미", "시현", "나래", "우진", "다솜"],
    "운영·지원부": ["소라", "유정", "민재", "서연", "준영", "강민", "현서", "도현", "나윤", "재민"],
}

FILE_A = """# 테스트 메모리 A

- 주 Google 계정 alpha@example.com으로 Gmail, Google Drive이 연결되어 있다 (2026-12-16).
- Notion은 처음에 남의 계정(old@example.com)으로 연결돼 있었으나, 루안의 계정 alpha@example.com으로 다시 연결했다.
- 반증 헌터대를 신설하고 헌터 3명을 영입했다. 크루 총원 65명.
- 체제 전환 (2026-12-16): 크루 63명 전원을 해고했다.
- 특화 기능 2종이 2026-12-16에 완성됐다. 반증 헌터와 캐릭터 동일성 잠금.
- 부서장은 정보탐색부 가온, 코드 작성부 단우다.
- 전 인원 62명의 캐릭터 시트를 완성했다.
- 동시 가동 최적 구간 20~25명이다.
- 루루 크루 운영 규칙 8개가 확정됐다.
"""

FILE_C = """# 테스트 노트 C

- 주 Google 계정 beta@example.com으로 Gmail이 연결되어 있다.
- Gmail은 연결되지 않았다.
- 체제 전환 (2026-12-15): 크루 63명 전원을 해고했다.
- 체제 전환 (2026-13-40) 기록이 있다.
- 크루 총원 64명이다.
- 전 인원 61명이다.
- 반증 헌터와 캐릭터 동일성 잠금 개발이 진행 중이다.
- 정보탐색부 — 부서장 테오. 수집 총괄을 맡는다.

### 정보탐색부 (10명, 확정)

- 테오 — 수집 총괄
- 라온 — 웹 탐색
- 다온 — 문서 수집
- 세온 — SNS 탐색
- 지온 — 데이터 수집
- 가온 — 정밀 검사
- 한결 — 사실 검증
- 유나 — 출처 확인
- 도윤 — 보고서 작성
"""


def build_file_b() -> str:
    lines = [
        "# 테스트 명단 B",
        "",
        "- 주 Google 계정은 ALPHA@example.com이다.",
        "- 체제 전환 (2026년 12월 16일)에 크루 63명 전원을 해고했다.",
        "- 반증 헌터 개발이 완료됐다.",
        "- 전 인원 62 명이다.",
        "- 동시 가동 최적 구간은 20-25명이다.",
        "- 부서장은 정보탐색부 가온이다. 최종 판정은 정보탐색부장 가온이 맡는다.",
        "",
        "## 운영 규칙 (2026-12-16 확정)",
        "",
    ]
    lines += [f"{i}. 규칙 {i}" for i in range(1, 12)]
    lines += ["", "## 부서 구성", ""]
    for dept, names in DEPT_NAMES.items():
        lines.append(f"### {dept} (10명, 확정)")
        lines.append("")
        lines += [f"- {n} — 역할" for n in names]
        lines.append("")
    return "\n".join(lines)


def dirs_for(root: Path) -> dict:
    return {"data": root / "data", "cases": root / "cases", "out": root / "output"}


def scan_args(d: dict, files: list[Path]) -> list[str]:
    return ["scan", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
            "--output-dir", str(d["out"]), "--files", *[str(f) for f in files]]


def load_scan(d: dict) -> dict:
    return json.loads((d["data"] / "latest_scan.json").read_text(encoding="utf-8"))


def conflict_map(scan: dict) -> dict[str, dict]:
    return {c["attribute"]: c for c in scan["conflicts"] if c["type"] == "value_conflict"}


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="memory-court-composite-"))
    print(f"작업 디렉터리: {work}")
    print("=== 기억 충돌 재판소 복합 검수 (변수 10종 단일 복합 문제) ===")

    fa, fb, fc = work / "memory_a.md", work / "roster_b.md", work / "notes_c.md"
    fa.write_text(FILE_A, encoding="utf-8")
    fb.write_text(build_file_b(), encoding="utf-8")
    fc.write_text(FILE_C, encoding="utf-8")
    d = dirs_for(work / "court1")

    # ------------------------------------------------------------------
    # 복합 스캔 1회: V1·V2·V4·V5 탐지 + V3·V6 오탐 없음을 한 번에
    # ------------------------------------------------------------------
    code, out = run_cli(*scan_args(d, [fa, fb, fc]))
    scan = load_scan(d)
    cmap = conflict_map(scan)
    claims = scan["claims"]
    print(f"[복합 스캔] exit={code}, 주장 {len(claims)}건, 충돌 {len(scan['conflicts'])}건")
    for c in scan["conflicts"]:
        print(f"    - {c['case_id']} {c['attribute']} {c['values']} ({c['type']})")

    def has(attr, values):
        c = cmap.get(attr)
        return bool(c) and set(values) <= set(c["values"])

    # V1 수치 충돌: 총원 65/64, 기본 총원 62/61, 부서 인원 10/9(파생), 규칙 8/11(파생)
    v1 = (has("crew.grand_total", {"65", "64"}) and has("crew.base_total", {"62", "61"})
          and has("dept.정보탐색부.member_count", {"10", "9"}) and has("rules.count", {"8", "11"}))
    record("V1 수치 충돌 탐지", code == 1 and v1,
           f"exit={code}(기대 1), grand={cmap.get('crew.grand_total', {}).get('values')}, "
           f"base={cmap.get('crew.base_total', {}).get('values')}, "
           f"dept={cmap.get('dept.정보탐색부.member_count', {}).get('values')}, "
           f"rules={cmap.get('rules.count', {}).get('values')}")

    # V2 날짜 충돌: 체제 전환일 2026-12-16 vs 2026-12-15
    regime = cmap.get("event.regime_change.date", {})
    record("V2 날짜 충돌 탐지", set(regime.get("values", [])) == {"2026-12-16", "2026-12-15"},
           f"체제 전환일 값={regime.get('values')}")

    # V3 표기 차이 오탐 방지: 날짜 형식(2026년 12월 16일), 범위(20~25 vs 20-25),
    #    띄어쓰기(62 명), 이메일 대소문자(ALPHA@), 상태 동의어(완료=완성)
    regime_claims = [c for c in claims if c["attribute"] == "event.regime_change.date" and c["valid"]]
    korean_fmt = any(c["raw"] == "2026년 12월 16일" and c["value"] == "2026-12-16" for c in regime_claims)
    range_ok = "ops.concurrent_range" not in cmap
    spacing_ok = any(c["attribute"] == "crew.base_total" and "62 명" in c["quote"] and c["value"] == "62"
                     for c in claims)
    email_case_ok = any(c["attribute"] == "account.primary_email" and c["raw"] == "ALPHA@example.com"
                        and c["value"] == "alpha@example.com" for c in claims)
    synonym_ok = any(c["attribute"] == "feature.hunter.status" and c["raw"] == "완료"
                     and c["value"] == "completed" for c in claims)
    dismissed_ok = "crew.dismissed_count" not in cmap
    record("V3 표기 차이 오탐 방지",
           korean_fmt and range_ok and spacing_ok and email_case_ok and synonym_ok and dismissed_ok,
           f"날짜형식={korean_fmt}, 범위충돌없음={range_ok}, 띄어쓰기={spacing_ok}, "
           f"이메일대소문자={email_case_ok}, 상태동의어={synonym_ok}, 해고인원일치={dismissed_ok}")

    # V4 상태 충돌: 기능 상태 completed/in_progress (2종), Gmail connected/not_connected
    v4 = (has("feature.hunter.status", {"completed", "in_progress"})
          and has("feature.identity_lock.status", {"completed", "in_progress"})
          and has("service.Gmail.status", {"connected", "not_connected"}))
    record("V4 상태 충돌 탐지", v4,
           f"hunter={cmap.get('feature.hunter.status', {}).get('values')}, "
           f"identity={cmap.get('feature.identity_lock.status', {}).get('values')}, "
           f"gmail={cmap.get('service.Gmail.status', {}).get('values')}")

    # V5 식별자 충돌: 주 계정 이메일 alpha/beta, 정보탐색부장 가온/테오
    v5 = (has("account.primary_email", {"alpha@example.com", "beta@example.com"})
          and has("dept.정보탐색부.leader", {"가온", "테오"}))
    record("V5 식별자 충돌 탐지", v5,
           f"email={cmap.get('account.primary_email', {}).get('values')}, "
           f"leader={cmap.get('dept.정보탐색부.leader', {}).get('values')}")

    # V6 역사적 서술 오탐 방지: Notion 과거 계정·해제 서술이 현재 충돌로 잡히지 않음
    notion_email_ok = "account.notion_email" not in cmap
    historical_kept = any(c["attribute"] == "account.notion_email" and c["value"] == "old@example.com"
                          and c["temporal"] == "historical" for c in claims)
    notion_svc_ok = "service.Notion.status" not in cmap
    record("V6 역사적 서술 오탐 방지", notion_email_ok and historical_kept and notion_svc_ok,
           f"과거계정충돌없음={notion_email_ok}, 과거주장보존={historical_kept}, Notion상태충돌없음={notion_svc_ok}")

    # V7 사건 파일·주장 구조 품질
    required_keys = {"attribute", "value", "raw", "source", "line", "quote", "extractor", "temporal", "valid"}
    claims_ok = all(required_keys <= set(c) for c in claims) and len(claims) > 0
    claims_file = json.loads((d["out"] / "claims.json").read_text(encoding="utf-8"))
    case_quality = True
    case_detail = []
    for c in scan["conflicts"]:
        p = d["cases"] / f"{c['case_id']}.md"
        if not p.exists():
            case_quality = False
            case_detail.append(f"{c['case_id']} 파일 없음")
            continue
        text = p.read_text(encoding="utf-8")
        quotes_ok = all(x["quote"] in text for x in c["claims"] if x["line"])
        loc_ok = all(f"{Path(x['source']).name}:{x['line']}" in text for x in c["claims"] if x["line"])
        vals_ok = all(f"`{v}`" in text for v in c["values"])
        if not (quotes_ok and loc_ok and vals_ok and "원문 인용" in text):
            case_quality = False
            case_detail.append(f"{c['case_id']} 인용={quotes_ok} 위치={loc_ok} 값={vals_ok}")
    report_text = (d["out"] / "scan_report.md").read_text(encoding="utf-8")
    report_ok = all(c["case_id"] in report_text for c in scan["conflicts"])
    record("V7 사건 파일·주장 구조 품질",
           claims_ok and len(claims_file) == len(claims) and case_quality and report_ok,
           f"주장구조={claims_ok}, 사건파일={case_quality} {case_detail}, 리포트={report_ok}")

    # ------------------------------------------------------------------
    # V10 (앞부분): 판결 거부 + 무효 날짜 사건
    # ------------------------------------------------------------------
    invalid_cases = [c for c in scan["conflicts"] if c["type"] == "invalid_value"]
    invalid_ok = any(c["attribute"] == "event.regime_change.date" and c["values"] == ["2026-13-40"]
                     for c in invalid_cases)
    grand = cmap["crew.grand_total"]
    c_unknown, o_unknown = run_cli("verdict", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                                   "--output-dir", str(d["out"]), "--case", "CASE-000000000000",
                                   "--adopt", "65", "--reason", "테스트")
    c_badadopt, o_badadopt = run_cli("verdict", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                                     "--output-dir", str(d["out"]), "--case", grand["case_id"],
                                     "--adopt", "999", "--reason", "테스트")
    # ------------------------------------------------------------------
    # V8: 판결 → 재스캔 판례 적용 → 문구 변경 후에도 판례 유지 → 전건 판결 시 게이트 통과
    # ------------------------------------------------------------------
    c_verdict, o_verdict = run_cli("verdict", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                                   "--output-dir", str(d["out"]), "--case", grand["case_id"],
                                   "--adopt", "65", "--reason", "헌터 3명 신설이 반영된 최신 총원이다",
                                   "--action", "이후 모든 보고에서 크루 총원은 65명으로 표기한다")
    c_rescan1, _ = run_cli(*scan_args(d, [fa, fb, fc]))
    scan2 = load_scan(d)
    grand2 = next(c for c in scan2["conflicts"] if c["attribute"] == "crew.grand_total")
    covered1 = grand2["status"] == "precedent_covered" and grand2["precedent"]["adopted_value"] == "65"
    # 문구만 바꾸고 값은 유지 → 지문 동일 → 판례 재사용
    fc.write_text(FILE_C.replace("크루 총원 64명이다.", "크루 총원 64명으로 기록됐다."), encoding="utf-8")
    c_rescan2, _ = run_cli(*scan_args(d, [fa, fb, fc]))
    scan3 = load_scan(d)
    grand3 = next(c for c in scan3["conflicts"] if c["attribute"] == "crew.grand_total")
    covered2 = grand3["status"] == "precedent_covered" and grand3["fingerprint"] == grand["fingerprint"]
    case_text = (d["cases"] / f"{grand['case_id']}.md").read_text(encoding="utf-8")
    case_updated = "판결 완료" in case_text and "채택 값: `65`" in case_text
    # 남은 사건 전부 판결
    for c in scan3["conflicts"]:
        if c["status"] == "open":
            adopt = "2026-12-16" if c["type"] == "invalid_value" else c["values"][0]
            cc, oo = run_cli("verdict", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                             "--output-dir", str(d["out"]), "--case", c["case_id"], "--adopt", adopt,
                             "--reason", "복합 검수용 판결 근거", "--action", "채택 값을 기준으로 이후 기록을 통일한다")
            assert cc == 0, f"판결 실패 {c['case_id']}: {oo}"
    c_rescan3, _ = run_cli(*scan_args(d, [fa, fb, fc]))
    scan4 = load_scan(d)
    gate_ok = c_rescan3 == 0 and all(c["status"] == "precedent_covered" for c in scan4["conflicts"])
    c_prec, o_prec = run_cli("precedents", "--data-dir", str(d["data"]), "--json")
    precedents = json.loads(o_prec) if c_prec == 0 else []
    prec_ok = any(p["fingerprint"] == grand["fingerprint"] and p["adopted_value"] == "65" for p in precedents)
    record("V8 판결·판례 재사용",
           c_verdict == 0 and covered1 and covered2 and case_updated and gate_ok and prec_ok,
           f"판결exit={c_verdict}, 재스캔판례={covered1}, 문구변경후유지={covered2}, "
           f"사건파일갱신={case_updated}, 전건판결후게이트exit={c_rescan3}, 판례목록={prec_ok}")

    # ------------------------------------------------------------------
    # V9: changelog — 왜·행동 변화 + 스캔 간 미판결 변경 감지
    # ------------------------------------------------------------------
    c_ch1, o_ch1 = run_cli("changelog", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                           "--output-dir", str(d["out"]))
    ch1 = (d["out"] / "CHANGELOG.md").read_text(encoding="utf-8")
    ch_ok1 = ("왜 바뀌었는가" in ch1 and "행동 변화" in ch1 and "`65`" in ch1
              and "헌터 3명 신설이 반영된 최신 총원이다" in ch1
              and "이후 모든 보고에서 크루 총원은 65명으로 표기한다" in ch1)
    fa.write_text(FILE_A.replace("헌터 3명", "헌터 4명"), encoding="utf-8")
    c_rescan4, _ = run_cli(*scan_args(d, [fa, fb, fc]))
    c_ch2, o_ch2 = run_cli("changelog", "--data-dir", str(d["data"]), "--cases-dir", str(d["cases"]),
                           "--output-dir", str(d["out"]))
    ch2 = (d["out"] / "CHANGELOG.md").read_text(encoding="utf-8")
    ch_ok2 = "crew.hunter_count" in ch2 and "미판결 변경" in ch2
    record("V9 changelog 생성", c_ch1 == 0 and ch_ok1 and ch_ok2,
           f"판결이력(왜·행동)={ch_ok1}, 스캔차이 미판결변경 감지={ch_ok2}")

    # ------------------------------------------------------------------
    # V10 (뒷부분): 깨진 입력·빈 입력
    # ------------------------------------------------------------------
    d2 = dirs_for(work / "court2")
    c_missing, o_missing = run_cli(*scan_args(d2, [work / "no_such_file.md"]))
    c_dirpath, o_dirpath = run_cli(*scan_args(d2, [work]))
    empty = work / "empty.md"
    empty.write_text("", encoding="utf-8")
    prose = work / "prose.md"
    prose.write_text("# 메모\n\n오늘은 날씨가 좋다. 특별한 기록은 없다.\n", encoding="utf-8")
    c_empty, o_empty = run_cli(*scan_args(d2, [empty]))
    scan_empty = load_scan(d2)
    c_prose, o_prose = run_cli(*scan_args(d2, [prose]))
    scan_prose = load_scan(d2)
    d3 = dirs_for(work / "court3")
    d3["data"].mkdir(parents=True, exist_ok=True)
    (d3["data"] / "precedents.jsonl").write_text("{깨진 json\n", encoding="utf-8")
    c_broken, o_broken = run_cli(*scan_args(d3, [fa]))
    v10 = (invalid_ok and c_unknown == 2 and c_badadopt == 2
           and c_missing == 2 and "Traceback" not in o_missing
           and c_dirpath == 2 and "Traceback" not in o_dirpath
           and c_empty == 0 and len(scan_empty["claims"]) == 0
           and c_prose == 0 and len(scan_prose["claims"]) == 0
           and c_broken == 2 and "Traceback" not in o_broken)
    record("V10 깨진 입력·빈 입력·무효 값 처리", v10,
           f"무효날짜사건={invalid_ok}, 없는사건판결exit={c_unknown}, 목록밖채택exit={c_badadopt}, "
           f"없는파일={c_missing}, 디렉터리={c_dirpath}, 빈파일={c_empty}, 주장없음={c_prose}, 깨진판례={c_broken} (기대 2/2/2/2/0/0/2)")

    # ------------------------------------------------------------------
    # 실제 데이터 스모크 (읽기 전용, 변수 판정에는 미포함)
    # ------------------------------------------------------------------
    d_real = dirs_for(work / "court-real")
    real_files = [HOME / "MEMORY.md", HOME / "workspace/party/roster.md", HOME / "workspace/party/elite-agents.md"]
    c_real, o_real = run_cli(*scan_args(d_real, real_files))
    real_scan = load_scan(d_real)
    real_conflicts = [f"{c['attribute']}={c['values']}" for c in real_scan["conflicts"]]
    print(f"\n[실제 데이터 스모크] exit={c_real}, 주장 {len(real_scan['claims'])}건, 충돌 {len(real_scan['conflicts'])}건")
    for rc in real_conflicts:
        print(f"    - {rc}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== 복합 검수 결과: {passed}/10 통과 ===")
    summary = {"passed": passed, "total": 10,
               "variables": [{"var": v, "pass": ok, "detail": det} for v, ok, det in RESULTS],
               "real_smoke": {"exit": c_real, "claims": len(real_scan["claims"]),
                              "conflicts": real_conflicts}}
    (work / "composite_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"요약: {work / 'composite_summary.json'}")
    if passed == 10:
        print("전 변수 통과 — 강화 검수 완료.")
        return 0
    print("실패 변수 있음 — 기능을 강화하고 전체 재검사하라.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
