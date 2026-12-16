#!/usr/bin/env python3
"""결정 계보 탐정 복합 검사 — 루안 강화 검수 프로토콜.

테스트 변수 10가지를 하나의 복합 시나리오(같은 저장소·문서 흐름)로 묶어
한 번에 전부 검사한다. 하나라도 실패하면 전체 실패(강화 후 전체 재검사).

변수:
  V1 스키마 검증 — 필수 필드/탈락 이유/채택=탈락 중복/유효기간 역전 거부
  V2 JSON 저장 왕복 + 중복 ID 거부
  V3 문서 추출 정확도 — 결정 문장 포착, 직함·비결정 문장 제외
  V4 원문 인용 검증 — 진짜 인용 통과, 조작 인용 실패, 공백 변형 통과
  V5 superseded 계보 — A→B→C 체인 양방향 링크·상태 전이
  V6 계보 무결성 거부 — 자기참조/없는 대상/순환 링크 거부
  V7 계보 리포트 — 트리 순서·분기 탐지·체인 렌더링
  V8 유효기간 재검토 — 만료 안건화, 미만료 제외, 경계일(기준일 당일) 제외
  V9 키워드 재검토 — 스캔 문서 감지 시 안건화, 미감지 제외, 대체된 결정 제외
  V10 실제 문서 통합 — MEMORY.md·roster.md 추출 전건 인용검증 + 임무대장 import + CLI E2E
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lineage as L

HOME = Path.home()
RESULTS: list[tuple[str, bool, str]] = []


def check(var: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((var, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'} [{var}] {detail}")


def base_decision(**kw) -> dict:
    d = {
        "title": "테스트 결정", "context": "복합 검사 맥락", "chosen": "안 A",
        "date": "2026-01-01", "options_considered": ["안 A", "안 B"],
        "rejected_alternatives": [{"option": "안 B", "reason": "비용 과다"}],
        "accepted_downsides": ["초기 속도 느림"], "valid_until": None,
        "revisit_conditions": [], "supersedes": None,
        "source": {"path": "", "quote": "", "line": None, "verified": False},
        "tags": [],
    }
    d.update(kw)
    return d


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="lineage-test-"))
    store_path = tmp / "decisions.json"

    # ---------- V1 스키마 검증 ----------
    bad_cases = {
        "context 누락": base_decision(context="  "),
        "chosen 누락": base_decision(chosen=""),
        "탈락 이유 누락": base_decision(rejected_alternatives=[{"option": "안 B", "reason": ""}]),
        "채택=탈락 중복": base_decision(rejected_alternatives=[{"option": "안 A", "reason": "x"}]),
        "유효기간 역전": base_decision(valid_until="2025-12-31"),
        "날짜 형식 무효": base_decision(date="2026/01/01"),
        "keyword 조건에 keyword 없음": base_decision(
            revisit_conditions=[{"kind": "keyword", "keyword": "", "description": ""}]),
    }
    v1 = all(L.validate_decision(d) for d in bad_cases.values())
    v1 = v1 and not L.validate_decision(base_decision())
    check("V1 스키마 검증", v1, f"불량 {len(bad_cases)}종 전부 거부 + 정상 레코드 통과")

    # ---------- V2 저장 왕복 + 중복 ID ----------
    store = {"version": 1, "decisions": []}
    a = L.add_decision(store, base_decision(id="D-A", title="결정 A", date="2026-01-01",
                                            valid_until="2026-06-30",
                                            revisit_conditions=[{"kind": "keyword", "keyword": "예산 초과",
                                                                 "description": ""}]))
    L.save_store(store_path, store)
    reloaded = L.load_store(store_path)
    dup_rejected = False
    try:
        L.add_decision(reloaded, base_decision(id="D-A", title="중복"))
    except ValueError:
        dup_rejected = True
    v2 = (reloaded["decisions"][0]["chosen"] == "안 A" and dup_rejected
          and reloaded["decisions"][0]["rejected_alternatives"][0]["reason"] == "비용 과다")
    check("V2 저장 왕복·중복 거부", v2, "JSON 재로드 필드 보존 + 중복 ID 거부")
    store = reloaded

    # ---------- V3 추출 정확도 ----------
    doc = tmp / "doc.md"
    doc.write_text(
        "# 회의 기록\n\n"
        "- 파티 이름은 루루 원정대로 확정됐다.\n"
        "- 루안은 파티장이며 최종 결정권자다.\n"
        "- 오늘 점심 메뉴는 김치찌개로 정했다.\n"
        "- 날씨가 좋아서 산책을 했다.\n"
        "- 모든 회의 기록은 Notion에 작성하기로 했다.\n"
        "- 회의 기록은 Notion에 작성하기로 했다.\n"  # 중복 문장(표현 약간 다름)
        "- 검수는 3층 검수를 따른다.\n",
        encoding="utf-8")
    cands = L.extract_candidates(doc)
    quotes = [c["quote"] for c in cands]
    v3 = (any("확정됐다" in q for q in quotes)
          and any("작성하기로 했다" in q for q in quotes)
          and not any("결정권자" in q for q in quotes)
          and not any("산책" in q for q in quotes)
          and not any("김치찌개" in q for q in quotes) is False)  # '로 정했다'는 결정 표지 → 포착돼야 함
    check("V3 추출 정확도", v3, f"후보 {len(cands)}건: {quotes}")

    # ---------- V4 인용 검증 ----------
    text = doc.read_text(encoding="utf-8")
    v4 = (L.verify_quote("파티 이름은 루루 원정대로 확정됐다.", text)
          and not L.verify_quote("파티 이름은 은하 원정대로 확정됐다.", text)
          and L.verify_quote("파티  이름은\n루루 원정대로 확정됐다.", text)
          and all(c["verified"] for c in cands))
    check("V4 인용 검증", v4, "진짜 통과·조작 실패·공백 변형 통과·추출 전건 검증")

    # ---------- V5 superseded 체인 A→B→C ----------
    b = L.add_decision(store, base_decision(id="D-B", title="결정 B", date="2026-03-01",
                                            chosen="안 B", rejected_alternatives=[{"option": "안 A", "reason": "느림"}],
                                            supersedes="D-A", valid_until="2026-12-31"))
    c = L.add_decision(store, base_decision(id="D-C", title="결정 C", date="2026-09-01",
                                            chosen="안 C", rejected_alternatives=[{"option": "안 B", "reason": "비용"}],
                                            supersedes="D-B"))
    by_id = {d["id"]: d for d in store["decisions"]}
    chains, problems = L.build_chains(store["decisions"])
    v5 = (by_id["D-A"]["status"] == "superseded" and by_id["D-A"]["superseded_by"] == "D-B"
          and by_id["D-B"]["superseded_by"] == "D-C" and by_id["D-C"]["status"] == "active"
          and len(chains) == 1 and [d["id"] for d in chains[0]] == ["D-A", "D-B", "D-C"]
          and not problems)
    check("V5 superseded 체인", v5, f"체인 {[d['id'] for d in chains[0]] if chains else []}, 상태 전이 정상")

    # ---------- V6 무결성 거부 ----------
    rejects = 0
    for bad in (base_decision(id="D-X", supersedes="D-X"),
                base_decision(id="D-Y", supersedes="D-없는결정")):
        try:
            L.add_decision(store, bad)
        except ValueError:
            rejects += 1
    # 순환: D-C가 D-A를 대체하게 만들면 A→B→C→A 순환
    cyc = dict(by_id["D-C"])
    cyc["supersedes"] = "D-A"
    store2 = {"version": 1, "decisions": [dict(d) for d in store["decisions"]]}
    for d in store2["decisions"]:
        if d["id"] == "D-A":
            d["supersedes"] = "D-C"  # A가 C를 대체 → 순환 완성
    cyc_errs = L.validate_decision(
        next(d for d in store2["decisions"] if d["id"] == "D-A"), store2)
    v6 = rejects == 2 and any("순환" in e for e in cyc_errs)
    check("V6 무결성 거부", v6, f"자기참조·없는대상 거부 {rejects}/2, 순환 탐지: {cyc_errs}")

    # ---------- V7 리포트 ----------
    report = L.render_report(store, date(2026, 12, 16))
    # 분기: D-A를 또 다른 결정이 대체하면 문제로 보고돼야 함
    store3 = {"version": 1, "decisions": [dict(d) for d in store["decisions"]]}
    branch = base_decision(id="D-B2", title="분기 결정", date="2026-04-01", supersedes="D-A")
    store3["decisions"].append(branch)
    _, branch_problems = L.build_chains(store3["decisions"])
    v7 = ("체인 1" in report and "결정 A" in report and "결정 C" in report
          and report.index("결정 A") < report.index("결정 B") < report.index("결정 C")
          and "탈락:" in report and any("분기" in p for p in branch_problems))
    check("V7 계보 리포트", v7, "트리 순서 A<B<C + 탈락 대안 표기 + 분기 탐지")

    # ---------- V8 유효기간 재검토 ----------
    L.add_decision(store, base_decision(id="D-EXP", title="만료 결정", date="2026-01-05",
                                        valid_until="2026-06-30"))
    L.add_decision(store, base_decision(id="D-EDGE", title="경계 결정", date="2026-01-05",
                                        valid_until="2026-12-16"))
    L.add_decision(store, base_decision(id="D-FUT", title="미래 결정", date="2026-01-05",
                                        valid_until="2027-12-31"))
    as_of = date(2026, 12, 16)
    by_id = {d["id"]: d for d in store["decisions"]}
    v8 = (bool(L.revisit_reasons(by_id["D-EXP"], as_of, {}))
          and not L.revisit_reasons(by_id["D-EDGE"], as_of, {})   # 당일 만료는 아직 유효
          and not L.revisit_reasons(by_id["D-FUT"], as_of, {})
          and not L.revisit_reasons(by_id["D-A"], as_of, {}))     # 대체됨 → 제외
    check("V8 유효기간 재검토", v8, "만료만 안건화, 경계일·미래·대체됨 제외")

    # ---------- V9 키워드 재검토 ----------
    L.add_decision(store, base_decision(
        id="D-KW", title="키워드 결정", date="2026-02-01",
        revisit_conditions=[{"kind": "keyword", "keyword": "예산 초과", "description": ""}]))
    by_id = {d["id"]: d for d in store["decisions"]}
    scan_hit = {"scan.md": "이번 달 예산 초과가 발생했다."}
    scan_miss = {"scan.md": "예산은 정상 범위다."}
    v9 = (bool(L.revisit_reasons(by_id["D-KW"], as_of, scan_hit))
          and not L.revisit_reasons(by_id["D-KW"], as_of, scan_miss)
          and not L.revisit_reasons(by_id["D-KW"], as_of, {}))
    agenda, n = L.render_revisit(store, as_of, scan_hit)
    v9 = v9 and "D-EXP" in agenda and "D-KW" in agenda and "D-FUT" not in agenda and n == 2
    check("V9 키워드 재검토", v9, f"감지 시 안건화, 안건 {n}건(D-EXP·D-KW)")

    # ---------- V10 실제 문서 통합 + CLI E2E ----------
    real_cands = []
    for p in (HOME / "MEMORY.md", HOME / "workspace/party/roster.md"):
        if p.is_file():
            real_cands.extend(L.extract_candidates(p))
    v10a = len(real_cands) >= 5 and all(c["verified"] for c in real_cands)

    # 임무 대장 import (합성 대장)
    ledger = tmp / "missions.jsonl"
    ledger.write_text(json.dumps({
        "id": "2026-12-16-테스트임무", "title": "테스트 임무", "dept": "기록·문서부",
        "summary": "복합 검사", "date": "2026-12-16", "decisions": ["검수는 3층으로 한다"],
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    cli_store = tmp / "cli.json"
    py = sys.executable
    script = str(Path(__file__).parent / "lineage.py")

    def run(*args) -> subprocess.CompletedProcess:
        return subprocess.run([py, script, "--store", str(cli_store), *args],
                              capture_output=True, text=True)

    r1 = run("add", "--title", "CLI 결정", "--context", "E2E", "--chosen", "안 A",
             "--date", "2026-12-16", "--rejected", "안 B::비쌈", "--valid-until", "2026-12-31",
             "--revisit-keyword", "예산 초과")
    r2 = run("import-missions", "--ledger", str(ledger))
    r3 = run("extract", "--doc", str(doc), "--save", "--out", str(tmp / "cand.json"))
    r4 = run("report", "--as-of", "2026-12-16", "--out", str(tmp / "rep.md"))
    r5 = run("revisit", "--as-of", "2027-01-15", "--scan", str(doc), "--out", str(tmp / "agenda.md"))
    r6 = run("verify")
    cli_data = json.loads(cli_store.read_text(encoding="utf-8")) if cli_store.exists() else {}
    rep_text = (tmp / "rep.md").read_text(encoding="utf-8") if (tmp / "rep.md").exists() else ""
    agenda_text = (tmp / "agenda.md").read_text(encoding="utf-8") if (tmp / "agenda.md").exists() else ""
    v10 = (v10a and r1.returncode == 0 and r2.returncode == 0 and r3.returncode == 0
           and r4.returncode == 0 and r5.returncode == 0 and r6.returncode == 0
           and len(cli_data.get("decisions", [])) >= 3
           and "결정 계보 리포트" in rep_text and "CLI 결정" in agenda_text)
    check("V10 실제문서·CLI 통합", v10,
          f"실문서 후보 {len(real_cands)}건 전건 인용검증, CLI 결정 {len(cli_data.get('decisions', []))}건, "
          f"종료코드 {[r.returncode for r in (r1, r2, r3, r4, r5, r6)]}")

    # ---------- 종합 ----------
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n복합 검사: {passed}/{len(RESULTS)} 통과")
    for var, ok, detail in RESULTS:
        if not ok:
            print(f"  실패: {var} — {detail}")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
