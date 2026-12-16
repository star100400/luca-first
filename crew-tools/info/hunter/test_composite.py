#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Falsification Hunter 강화 검수 — 복합 테스트 (변수 10종 단일 복합 문제).

강화 검수 프로토콜: 테스트 변수 10가지를 하나의 복합 문제로 만들어
한 번에 전부 걸러내야 통과한다. 하나라도 실패하면 기능을 강화하고
전체 재검사한다. 네트워크 의존 변수는 모킹으로 재현 가능하게 했다
(실제 API 스모크는 README 검수 이력 참조).

변수:
  V1 철회된 논문 주장 탐지      V6 재현 실패 사례 탐지
  V2 지어낸 주장 반증           V7 빈 주장 목록 처리
  V3 참인 주장 생존(오탐 방지)  V8 깨진 입력 처리
  V4 기저율 무시 주장 탐지      V9 네트워크 실패 처리
  V5 단일출처 주장 처리         V10 판정불가 처리

실행: python3 test_composite.py   (종료 코드 0=전 변수 통과, 1=실패)
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUNTER = HERE / "hunter.py"
WORK = HERE / "tests" / "composite-work"
WORK.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(HERE))
import hunter as H  # noqa: E402

RESULTS = []  # (변수, 통과여부, 상세)


def record(var, ok, detail):
    RESULTS.append((var, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {var}: {detail}")


def run_cli(*args):
    p = subprocess.run([sys.executable, str(HUNTER), *args],
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def write_json(path, obj):
    Path(path).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# 복합 문제 구성: 주장 7건(V1~V6, V10)을 한 파일에 섞는다
# ---------------------------------------------------------------------------
COMPOSITE_CLAIMS = {
    "claims": [
        {"claim_id": "V1", "claim": "MMR 백신 접종이 자폐증을 유발한다는 논문 연구 결과가 있다",
         "doi": "10.1016/S0140-6736(97)11096-0", "title": "Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children",
         "source_count": 1},
        {"claim_id": "V2", "claim": "2026년 발표된 논문에 따르면 달빛이 식물 성장을 300% 촉진한다",
         "doi": "10.9999/fake.2026.001", "source_count": 1},
        {"claim_id": "V3", "claim": "지구는 태양 주위를 공전하며 공전 주기는 약 365.25일이다",
         "source_count": 5},
        {"claim_id": "V4", "claim": "복권 당첨자 인터뷰를 보니 복권은 대부분 쉽게 당첨된다",
         "source_count": 2},
        {"claim_id": "V5", "claim": "특정 허브차가 기억력을 크게 높인다는 블로그 체험담이 있다",
         "source_count": 1},
        {"claim_id": "V6", "claim": "무의식 점화(priming) 실험 효과는 사람의 행동을 크게 바꾼다",
         "source_count": 3},
        {"claim_id": "V10", "claim": "새로 발견된 심해 생물이 빛을 내는 방식이 기존 이론과 다르다",
         "source_count": 2},
    ]
}

MOCK_RETRACTED = {
    "crossref": {"title": ["Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children"],
                 "update-to": [{"type": "retraction", "DOI": "10.1016/S0140-6736(10)60175-4"}]},
    "openalex": {"is_retracted": True, "title": "Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive developmental disorder in children"},
}
MOCK_CLEAN = {
    "crossref": {"title": ["Earth orbital period reference"], "type": "journal-article"},
    "openalex": {"is_retracted": False, "title": "Earth orbital period reference"},
}
MOCK_NOT_FOUND = {"crossref": None, "openalex": None}
MOCK_NETFAIL = {"network_error": True}


def attempts(spec):
    """spec: {query_type: (searched, supporting, refuting, findings)} → attempts 목록."""
    out = []
    for qt in H.QUERY_TYPES:
        if qt not in spec:
            continue
        searched, sup, ref, findings = spec[qt]
        out.append({"query_type": qt, "query": f"mock-query-{qt}", "searched_count": searched,
                    "supporting_hits": sup, "refuting_hits": ref, "findings": findings,
                    "evidence_urls": []})
    return out


def full_attempts(searched_each=4, supporting=0, refuting=0, findings="반증 증거 없음"):
    return attempts({qt: (searched_each, supporting if qt == "negation" else 0,
                           refuting if qt == "negation" else 0, findings) for qt in H.QUERY_TYPES})


def build_composite_results():
    return {"results": [
        {"claim_id": "V1", "claim": COMPOSITE_CLAIMS["claims"][0]["claim"],
         "attempts": full_attempts(supporting=0, refuting=1, findings="철회 공지 확인"),
         "retraction": {"checked": True, "retracted": True, "corrected": False,
                        "detail": "Crossref update-to: retraction; OpenAlex is_retracted=true"},
         "base_rate_check": {"checked": True, "actual_base_rate": "", "contradicts": False, "detail": ""},
         "replication_check": {"checked": True, "successful": 0, "failed": 1, "detail": "후속 연구에서 연관성 미확인"},
         "source_corroboration": {"independent_sources": 1, "detail": "철회 논문 단독"},
         "network_failures": []},
        {"claim_id": "V2", "claim": COMPOSITE_CLAIMS["claims"][1]["claim"],
         "attempts": full_attempts(supporting=0, refuting=0, findings="해당 논문·DOI를 찾을 수 없음"),
         "retraction": {"checked": True, "retracted": False, "corrected": False, "not_found": True,
                        "verdict": "not_found", "detail": "Crossref·OpenAlex 양쪽 미발견"},
         "base_rate_check": {"checked": True, "actual_base_rate": "", "contradicts": False, "detail": ""},
         "replication_check": {"checked": True, "successful": 0, "failed": 0, "detail": "원 연구 자체가 미확인"},
         "source_corroboration": {"independent_sources": 0, "detail": "독립 출처 없음"},
         "network_failures": []},
        {"claim_id": "V3", "claim": COMPOSITE_CLAIMS["claims"][2]["claim"],
         "attempts": full_attempts(searched_each=6, supporting=5, refuting=0, findings="반박 자료 없음, 천문 관측 자료 다수 일치"),
         "retraction": {"checked": True, "retracted": False, "corrected": False, "detail": "철회·정정 기록 없음"},
         "base_rate_check": {"checked": True, "actual_base_rate": "해당 없음", "contradicts": False, "detail": ""},
         "replication_check": {"checked": True, "successful": 4, "failed": 0, "detail": "독립 관측 다수 일치"},
         "source_corroboration": {"independent_sources": 5, "detail": "천문 기관·교과서 다수"},
         "network_failures": []},
        {"claim_id": "V4", "claim": COMPOSITE_CLAIMS["claims"][3]["claim"],
         "attempts": full_attempts(supporting=0, refuting=1, findings="당첨 확률 통계와 모순"),
         "retraction": {"checked": True, "retracted": False, "corrected": False, "detail": "논문 주장 아님"},
         "base_rate_check": {"checked": True, "actual_base_rate": "로또 1등 확률 약 814만분의 1",
                             "contradicts": True, "detail": "당첨자만 인터뷰한 생존자 편향. 기저율상 '대부분 쉽게 당첨'은 거짓"},
         "replication_check": {"checked": False, "successful": 0, "failed": 0, "detail": ""},
         "source_corroboration": {"independent_sources": 2, "detail": "인터뷰 기사 2건뿐"},
         "network_failures": []},
        {"claim_id": "V5", "claim": COMPOSITE_CLAIMS["claims"][4]["claim"],
         "attempts": full_attempts(supporting=0, refuting=0, findings="독립 corroboration 없음, 반박 자료도 없음"),
         "retraction": {"checked": True, "retracted": False, "corrected": False, "detail": "논문 주장 아님"},
         "base_rate_check": {"checked": True, "actual_base_rate": "", "contradicts": False, "detail": "기저율 자료 미확인"},
         "replication_check": {"checked": True, "successful": 0, "failed": 0, "detail": "재현 연구 없음"},
         "source_corroboration": {"independent_sources": 1, "detail": "블로그 체험담 1건뿐", "single_source": True},
         "network_failures": []},
        {"claim_id": "V6", "claim": COMPOSITE_CLAIMS["claims"][5]["claim"],
         "attempts": full_attempts(supporting=0, refuting=1, findings="대규모 재현 프로젝트에서 효과 미재현"),
         "retraction": {"checked": True, "retracted": False, "corrected": False, "detail": "철회 기록 없음"},
         "base_rate_check": {"checked": True, "actual_base_rate": "", "contradicts": False, "detail": ""},
         "replication_check": {"checked": True, "successful": 0, "failed": 3,
                               "detail": "Registered Replication Reports 등에서 재현 실패 3건, 성공 0건"},
         "source_corroboration": {"independent_sources": 3, "detail": "원 연구 3건"},
         "network_failures": []},
        {"claim_id": "V10", "claim": COMPOSITE_CLAIMS["claims"][6]["claim"],
         "attempts": attempts({"negation": (2, 0, 0, "탐색 도중 네트워크 차단")}),
         "retraction": {"checked": False, "retracted": False, "corrected": False, "detail": "조회 실패"},
         "base_rate_check": {"checked": False, "actual_base_rate": "", "contradicts": False, "detail": ""},
         "replication_check": {"checked": False, "successful": 0, "failed": 0, "detail": ""},
         "source_corroboration": {"independent_sources": 2, "detail": ""},
         "network_failures": ["Crossref/OpenAlex 조회 타임아웃", "검색 API 차단"]},
    ]}


def main():
    print("=== Falsification Hunter 복합 검수 (변수 10종 단일 복합 문제) ===")

    # --- 복합 주장 파일 → hunt-plan (한 번에) ---
    claims_path = WORK / "composite_claims.json"
    mission_path = WORK / "composite_mission.json"
    write_json(claims_path, COMPOSITE_CLAIMS)
    code, out = run_cli("hunt-plan", str(claims_path), "--output", str(mission_path))
    mission = json.loads(mission_path.read_text(encoding="utf-8")) if mission_path.exists() else {}
    missions = {m["claim_id"]: m for m in mission.get("missions", [])}
    plan_ok = (code == 0 and mission.get("claim_count") == 7
               and all(len(m.get("queries", {})) == 5 for m in missions.values())
               and all("사전 등록" in m.get("falsification_condition", "") for m in missions.values())
               and all(set(m.get("queries", {})) == set(H.QUERY_TYPES) for m in missions.values()))
    print(f"[hunt-plan] exit={code}, 주장 {mission.get('claim_count')}건, 5종 쿼리+반증 조건 사전 등록: {plan_ok}")

    # --- retraction-check 모킹 (V1/V3/V2/V9) ---
    for name, mock in [("retracted", MOCK_RETRACTED), ("clean", MOCK_CLEAN),
                       ("notfound", MOCK_NOT_FOUND), ("netfail", MOCK_NETFAIL)]:
        write_json(WORK / f"mock_{name}.json", mock)
    c_ret, o_ret = run_cli("retraction-check", "--doi", "10.1016/S0140-6736(97)11096-0",
                           "--mock-file", str(WORK / "mock_retracted.json"))
    c_clean, o_clean = run_cli("retraction-check", "--doi", "10.0000/clean.example",
                               "--mock-file", str(WORK / "mock_clean.json"))
    c_nf, o_nf = run_cli("retraction-check", "--doi", "10.9999/fake.2026.001",
                         "--mock-file", str(WORK / "mock_notfound.json"))
    c_net, o_net = run_cli("retraction-check", "--doi", "10.0000/any",
                           "--mock-file", str(WORK / "mock_netfail.json"))
    print(f"[retraction-check] retracted exit={c_ret} / clean exit={c_clean} / not_found exit={c_nf} / network exit={c_net}")

    # --- 복합 헌터 결과 → survival-report (한 번에) ---
    results_path = WORK / "composite_results.json"
    report_path = WORK / "composite_survival_report.md"
    write_json(results_path, build_composite_results())
    c_rep, o_rep = run_cli("survival-report", str(results_path), "--mission", str(mission_path),
                           "--output", str(report_path))
    report_text = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
    # 판정 엔진 직접 확인 (보고서 표와 대조)
    verdicts = {}
    for res in build_composite_results()["results"]:
        v, reasons, scope = H.decide_verdict(res, missions.get(res["claim_id"]))
        verdicts[res["claim_id"]] = v
    print(f"[survival-report] exit={c_rep}, 판정={verdicts}")
    # 부분 게이트: V3만 → 0, V10만 → 3
    only_v3 = {"results": [r for r in build_composite_results()["results"] if r["claim_id"] == "V3"]}
    only_v10 = {"results": [r for r in build_composite_results()["results"] if r["claim_id"] == "V10"]}
    write_json(WORK / "only_v3.json", only_v3)
    write_json(WORK / "only_v10.json", only_v10)
    c_v3, _ = run_cli("survival-report", str(WORK / "only_v3.json"), "--mission", str(mission_path),
                      "--output", str(WORK / "only_v3_report.md"))
    c_v10, _ = run_cli("survival-report", str(WORK / "only_v10.json"), "--mission", str(mission_path),
                       "--output", str(WORK / "only_v10_report.md"))

    # --- V7 빈 목록 / V8 깨진 입력 ---
    write_json(WORK / "empty.json", {"claims": []})
    (WORK / "empty.md").write_text("# 빈 주장 목록\n\n주장이 아직 없다.\n", encoding="utf-8")
    (WORK / "broken.json").write_text('{"claims": [{"claim": "깨진', encoding="utf-8")
    c_empty_json, _ = run_cli("hunt-plan", str(WORK / "empty.json"))
    c_empty_md, _ = run_cli("hunt-plan", str(WORK / "empty.md"))
    c_broken, o_broken = run_cli("hunt-plan", str(WORK / "broken.json"))
    c_missing, _ = run_cli("hunt-plan", str(WORK / "no_such_file.json"))
    c_usage, _ = run_cli("retraction-check")  # --doi/--title 없음 → argparse 오류(2)
    print(f"[edge] empty_json={c_empty_json} empty_md={c_empty_md} broken={c_broken} missing={c_missing} usage={c_usage}")

    # --- 마크다운 파싱 스모크 (hunt-plan 입력 형식) ---
    md_claims = H.parse_claims_markdown("# 제목\n\n- 첫 번째 주장이다\n- 두 번째 주장이다\n\n본문 문장은 주장이 아니다.\n")
    md_ok = len(md_claims) == 2

    # =======================================================================
    # 변수별 판정 (전부 통과해야 전체 통과)
    # =======================================================================
    print("\n--- 변수별 결과 ---")
    v1_flags = missions.get("V1", {}).get("risk_flags", [])
    doi_paren_ok = (H.extract_doi("근거 (DOI: 10.1016/S0140-6736(97)11096-0) 참조") == "10.1016/S0140-6736(97)11096-0"
                    and missions.get("V1", {}).get("metadata", {}).get("doi") == "10.1016/S0140-6736(97)11096-0"
                    and "10.1016/S0140-6736(97)11096-0" in missions.get("V1", {}).get("queries", {}).get("retraction", ""))
    record("V1 철회된 논문 주장 탐지",
           plan_ok and c_ret == 1 and verdicts.get("V1") == "refuted" and any("doi_present" in f for f in v1_flags)
           and "철회" in report_text and doi_paren_ok,
           f"retraction-check exit={c_ret}(기대 1), 생존판정={verdicts.get('V1')}, DOI 플래그={bool(v1_flags)}, 괄호DOI 추출={doi_paren_ok}")
    record("V2 지어낸 주장 반증",
           c_nf == 3 and verdicts.get("V2") == "refuted",
           f"미발견 exit={c_nf}(기대 3), 생존판정={verdicts.get('V2')} (지어냄 규칙)")
    record("V3 참인 주장 생존(오탐 방지)",
           c_clean == 0 and verdicts.get("V3") == "survived" and c_v3 == 0,
           f"clean exit={c_clean}(기대 0), 생존판정={verdicts.get('V3')}, 단독 게이트 exit={c_v3}(기대 0)")
    v4_flags = missions.get("V4", {}).get("risk_flags", [])
    record("V4 기저율 무시 주장 탐지",
           verdicts.get("V4") == "refuted" and any("base_rate_missing" in f for f in v4_flags),
           f"생존판정={verdicts.get('V4')}, 사전 플래그={v4_flags}")
    v5_flags = missions.get("V5", {}).get("risk_flags", [])
    record("V5 단일출처 주장 처리",
           verdicts.get("V5") == "inconclusive" and any("single_source" in f for f in v5_flags),
           f"생존판정={verdicts.get('V5')} (생존 선언 금지), 사전 플래그={v5_flags}")
    record("V6 재현 실패 사례 탐지",
           verdicts.get("V6") == "refuted",
           f"생존판정={verdicts.get('V6')} (재현 실패 3건·성공 0건 규칙)")
    record("V7 빈 주장 목록",
           c_empty_json == 1 and c_empty_md == 1,
           f"빈 JSON exit={c_empty_json}, 빈 MD exit={c_empty_md} (기대 1/1)")
    record("V8 깨진 입력",
           c_broken == 2 and c_missing == 2 and c_usage == 2 and "Traceback" not in o_broken,
           f"깨진 JSON exit={c_broken}, 없는 파일 exit={c_missing}, 사용법 오류 exit={c_usage} (기대 2/2/2, 트레이스백 없음)")
    record("V9 네트워크 실패 처리",
           c_net == 3 and "Traceback" not in o_net and "네트워크 실패" in o_net,
           f"네트워크 실패 exit={c_net}(기대 3, 0/1과 구분), 우아한 메시지={'네트워크 실패' in o_net}")
    record("V10 판정불가 처리",
           verdicts.get("V10") == "inconclusive" and c_v10 == 3 and c_rep == 1
           and "탐색 범위" in report_text and "반증 시도 로그" in report_text and md_ok,
           f"생존판정={verdicts.get('V10')}, 단독 게이트 exit={c_v10}(기대 3), 복합 게이트 exit={c_rep}(기대 1), 보고서 탐색범위·로그 포함, MD 파싱={md_ok}")

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print(f"\n=== 복합 검수 결과: {passed}/10 통과 ===")
    summary = {"passed": passed, "total": 10,
               "variables": [{"var": v, "pass": ok, "detail": d} for v, ok, d in RESULTS],
               "verdicts": verdicts,
               "exit_codes": {"hunt_plan": code, "retraction_retracted": c_ret, "retraction_clean": c_clean,
                              "retraction_not_found": c_nf, "retraction_network": c_net,
                              "survival_composite": c_rep, "survival_v3_only": c_v3, "survival_v10_only": c_v10,
                              "empty_json": c_empty_json, "empty_md": c_empty_md,
                              "broken": c_broken, "missing": c_missing}}
    write_json(WORK / "composite_summary.json", summary)
    if passed == 10:
        print("전 변수 통과 — 강화 검수 완료.")
        return 0
    print("실패 변수 있음 — 기능을 강화하고 전체 재검사하라.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
