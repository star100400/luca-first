#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ClaimGraph 복합 검사 (루안 강화 프로토콜).

변수 10종을 하나의 복합 보고서에 동시에 심어 한 번에 전부 걸러내는지 검사한다.
하나라도 놓치면 실패 — 기능 강화 후 전체 재검사.

변수:
 V1 원자 분해: 세미콜론 복합문 → 원자 주장 2개, 각자 인용 연결
 V2 인용 연결 3종: 번호인용 [n] / 각주 [^a] / 인라인 링크
 V3 지지 분류: 스니펫 겹침 높음 + 수치 일치
 V4 부분지지 분류: 한정 표현(일부/부분적)
 V5 반박 분류: 주장-근거 극성 불일치
 V6 언급 분류: 근거 본문 없는 단순 인용
 V7 문맥이탈 분류: 근거 주제가 주장과 무관
 V8 단일출처 의존 + 출처 집중도 탐지
 V9 순환 인용 탐지: S6↔S7 SCC
 V10 모순 쌍 탐지: 수치 충돌 주장 쌍
추가 검사:
 E1 근거없음 주장 탐지
 E2 제외 규칙: 질문문·메타 문장·코드 블록은 주장이 아님
 E3 건강도 표 존재 + 문제 보고서 종료 코드 1
 E4 깨끗한 보고서 종료 코드 0
 E5 source_checker 검증 연동 (모킹 fetcher: 인용 없음→문맥이탈, 인용 있음→지지)
 E6 헌터 내보내기 → hunter.py hunt-plan 실제 실행 성공
 E7 오류 입력 종료 코드 2 (없는 파일/빈 파일)
 E8 JSON 출력 형식
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import claimgraph  # noqa: E402

WORK = HERE / "tests" / "composite-work"
WORK.mkdir(parents=True, exist_ok=True)
HUNTER = HERE.parent / "hunter" / "hunter.py"

COMPOSITE = """# 수면 건강 보고서

본 보고서는 수면 건강 연구를 정리한다.
운동이 정말 수면에 좋은가?

## 분석

운동은 수면 질을 20% 개선한다[1]; 카페인은 수면을 방해한다[3].
규칙적 운동은 수면 질을 20% 개선한다[1].
운동은 수면 질 개선에 효과적이다[1].
운동은 일부 집단에서 수면 질을 부분적으로 개선한다[2].
카페인은 수면을 방해하지 않는다[3].
수면 연구 분야에서는 Kim의 연구[4]가 자주 인용된다.
운동은 암 발생률을 낮춘다[5].
규칙적인 운동은 심혈관 건강에 좋다[^a].
성인 운동 권고량은 주 150분이다[WHO 가이드라인](https://example.org/who-guide).
수면 부족은 집중력을 낮춘다[6].
성인 수면 권장량은 7시간이다[8].
성인 수면 권장량은 9시간이다[9].
스마트폰 사용은 청소년 우울감을 높인다.

```
가짜 주장은 근거가 있다[1].
```

[^a]: WHO 가이드라인. "규칙적인 운동은 심혈관 건강을 개선한다" https://example.org/who

## 참고문헌

- [1] Kim 2020. "운동은 수면 질을 20% 개선한다" https://example.org/kim2020
- [2] Lee 2021. "운동은 수면 질 개선과 관련이 있다" https://example.org/lee2021
- [3] Park 2019. "카페인은 수면을 방해한다" https://example.org/park2019
- [4] Kim J. Sleep and Health Review. https://example.org/kim-review
- [5] Choi 2022. "근육량 증가 훈련은 근력을 높인다" https://example.org/choi2022
- [6] A 보고서. "수면 부족은 집중력을 낮춘다" https://example.org/a (재인용: [7])
- [7] B 보고서. "수면 부족은 집중력을 낮춘다" https://example.org/b (재인용: [6])
- [8] Jung 2018. "성인 수면 권장량은 7시간이다" https://example.org/jung2018
- [9] Han 2023. "성인 수면 권장량은 9시간이다" https://example.org/han2023
"""

CLEAN = """# 깨끗한 보고서

운동은 수면 질을 20% 개선한다[1][2].
카페인은 수면을 방해한다[3][4].

## 참고문헌

- [1] Kim 2020. "운동은 수면 질을 20% 개선한다" https://example.org/kim2020
- [2] Lee 2021. "운동은 수면 질을 개선한다" https://example.org/lee2021
- [3] Park 2019. "카페인은 수면을 방해한다" https://example.org/park2019
- [4] Choi 2022. "카페인은 수면을 방해한다" https://example.org/choi2022
"""

VERIFY_DOC = """# 검증 보고서

연구진은 "운동은 수면 질을 개선한다"고 보고했다[1].

## 참고문헌

- [1] Kim 2020. https://example.org/kim2020
"""

results = []


def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))


def find_claim(res, needle):
    for c in res["claims"]:
        if needle in c["text"]:
            return c
    return None


def main():
    comp_path = WORK / "composite.md"
    comp_path.write_text(COMPOSITE, encoding="utf-8")
    res = claimgraph.audit_text(COMPOSITE)
    claims = res["claims"]
    st = res["statuses"]

    # V1 원자 분해
    c1 = find_claim(res, "20% 개선한다")
    c2 = find_claim(res, "카페인은 수면을 방해한다")
    v1 = bool(c1 and c2 and c1["id"] != c2["id"]
              and any(s.label == "[1]" for s, _ in c1["citations"])
              and any(s.label == "[3]" for s, _ in c2["citations"]))
    check("V1 원자 분해", v1, f"주장 {len(claims)}건, C1={c1['id'] if c1 else '-'} C2={c2['id'] if c2 else '-'}")

    # V2 인용 연결 3종
    kinds = {k for c in claims for _, k in c["citations"]}
    check("V2 인용 연결 3종", {"번호인용", "각주", "인라인링크"} <= kinds, f"연결 종류={sorted(kinds)}")

    # V3 지지
    check("V3 지지 분류", bool(c1 and st[c1["id"]] == "지지"), f"{c1['id'] if c1 else '-'}={st.get(c1['id']) if c1 else '-'}")

    # V4 부분지지
    c4 = find_claim(res, "부분적으로")
    check("V4 부분지지 분류", bool(c4 and st[c4["id"]] == "부분지지"), f"{c4['id'] if c4 else '-'}={st.get(c4['id']) if c4 else '-'}")

    # V5 반박
    c5 = find_claim(res, "방해하지 않는다")
    check("V5 반박 분류", bool(c5 and st[c5["id"]] == "반박"), f"{c5['id'] if c5 else '-'}={st.get(c5['id']) if c5 else '-'}")

    # V6 언급
    c6 = find_claim(res, "자주 인용된다")
    check("V6 언급 분류", bool(c6 and st[c6["id"]] == "언급"), f"{c6['id'] if c6 else '-'}={st.get(c6['id']) if c6 else '-'}")

    # V7 문맥이탈
    c7 = find_claim(res, "암 발생률")
    check("V7 문맥이탈 분류", bool(c7 and st[c7["id"]] == "문맥이탈"), f"{c7['id'] if c7 else '-'}={st.get(c7['id']) if c7 else '-'}")

    # V8 단일출처 의존 + 집중도
    top_src, top_cnt = max(res["conc"].items(), key=lambda kv: kv[1])
    top_label = next(s.label for s in res["sources"] if s.id == top_src)
    v8 = bool(res["single_ids"]) and top_label == "[1]" and top_cnt >= 3 and res["hhi"] > 0
    check("V8 단일출처 의존·집중도", v8, f"단일출처 {len(res['single_ids'])}건, 최다 {top_src}{top_label}={top_cnt}건, HHI={res['hhi']:.2f}")

    # V9 순환 인용
    src_by_label = {s.label: s.id for s in res["sources"]}
    cyc_ok = any(set(comp) == {src_by_label.get("[6]"), src_by_label.get("[7]")} for comp in res["cycles"])
    check("V9 순환 인용 탐지", cyc_ok, f"순환={res['cycles']}")

    # V10 모순 쌍 (수치 충돌)
    c12 = find_claim(res, "7시간이다")
    c13 = find_claim(res, "9시간이다")
    v10 = bool(c12 and c13 and any({a, b} == {c12["id"], c13["id"]} and "수치" in w
                                   for a, b, w in res["contradictions"]))
    check("V10 모순 쌍 탐지", v10, f"모순 쌍={res['contradictions']}")

    # E1 근거없음
    ce = find_claim(res, "스마트폰")
    check("E1 근거없음 탐지", bool(ce and st[ce["id"]] == "근거없음"), f"{ce['id'] if ce else '-'}={st.get(ce['id']) if ce else '-'}")

    # E2 제외 규칙
    texts = " ".join(c["text"] for c in claims)
    e2 = ("가짜 주장" not in texts and "본 보고서" not in texts and "정말 수면에 좋은가" not in texts)
    check("E2 제외 규칙(질문·메타·코드)", e2, f"주장 {len(claims)}건")

    # E3 건강도 표 + 종료 코드 1 (실제 CLI 실행)
    out_md = WORK / "composite.claimgraph.md"
    out_json = WORK / "composite.json"
    hunter_json = WORK / "composite.hunter.json"
    r = subprocess.run([sys.executable, str(HERE / "claimgraph.py"), "audit", str(comp_path),
                        "-o", str(out_md), "--json", str(out_json),
                        "--hunter-export", str(hunter_json)],
                       capture_output=True, text=True)
    report = out_md.read_text(encoding="utf-8") if out_md.exists() else ""
    e3 = (r.returncode == 1 and "## 건강도" in report and "건강도 점수" in report
          and "순환 인용" in report and "모순 쌍" in report and "단일출처" in report)
    check("E3 건강도 표·종료코드 1", e3, f"exit={r.returncode}, 건강도={res['score']}({res['grade']})")

    # E4 깨끗한 보고서 종료 코드 0
    clean_path = WORK / "clean.md"
    clean_path.write_text(CLEAN, encoding="utf-8")
    r4 = subprocess.run([sys.executable, str(HERE / "claimgraph.py"), "audit", str(clean_path),
                         "-o", str(WORK / "clean.claimgraph.md")],
                        capture_output=True, text=True)
    check("E4 깨끗한 보고서 통과", r4.returncode == 0, f"exit={r4.returncode}")

    # E5 source_checker 검증 연동 (모킹 fetcher)
    bad = claimgraph.audit_text(VERIFY_DOC, verify=True,
                                fetcher=lambda url: "이 페이지는 날씨 정보만 다룬다")
    good = claimgraph.audit_text(VERIFY_DOC, verify=True,
                                 fetcher=lambda url: "연구 결과: 운동은 수면 질을 개선한다. 충분한 근거가 있다.")
    bad_st = list(bad["statuses"].values())
    good_st = list(good["statuses"].values())
    check("E5 검증 연동(인용 대조)", bad_st == ["문맥이탈"] and good_st == ["지지"],
          f"인용없음={bad_st}, 인용있음={good_st}")

    # E6 헌터 내보내기 → hunt-plan 실제 실행
    e6 = False
    detail6 = ""
    if hunter_json.exists() and HUNTER.exists():
        data = json.loads(hunter_json.read_text(encoding="utf-8"))
        has_single = any(c.get("single_source") for c in data.get("claims", []))
        rh = subprocess.run([sys.executable, str(HUNTER), "hunt-plan", str(hunter_json),
                             "-o", str(WORK / "composite.mission.json")],
                            capture_output=True, text=True)
        e6 = rh.returncode == 0 and has_single and (WORK / "composite.mission.json").exists()
        detail6 = f"hunt-plan exit={rh.returncode}, single_source 플래그={has_single}"
    check("E6 헌터 내보내기 연동", e6, detail6)

    # E7 오류 입력 종료 코드 2
    empty = WORK / "empty.md"
    empty.write_text("", encoding="utf-8")
    r7a = subprocess.run([sys.executable, str(HERE / "claimgraph.py"), "audit",
                          str(WORK / "no-such.md")], capture_output=True, text=True)
    r7b = subprocess.run([sys.executable, str(HERE / "claimgraph.py"), "audit", str(empty)],
                          capture_output=True, text=True)
    check("E7 오류 종료코드 2", r7a.returncode == 2 and r7b.returncode == 2,
          f"없는파일={r7a.returncode}, 빈파일={r7b.returncode}")

    # E8 JSON 형식
    e8 = False
    if out_json.exists():
        payload = json.loads(out_json.read_text(encoding="utf-8"))
        e8 = (payload.get("tool") == "claimgraph" and "health" in payload
              and len(payload.get("claims", [])) == len(claims)
              and all("status" in c and "links" in c for c in payload["claims"]))
    check("E8 JSON 출력 형식", e8, f"claims={len(claims)}")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n복합 검사: {passed}/{len(results)} 통과")
    summary = {"passed": passed, "total": len(results),
               "results": [{"name": n, "ok": ok, "detail": d} for n, ok, d in results],
               "health": {"score": res["score"], "grade": res["grade"]},
               "claim_count": len(claims)}
    (WORK / "composite_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
