#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Claim Watchtower 복합 검사 (루안 강화 검수 프로토콜).

테스트 변수 10가지를 하나의 복합 시나리오로 만들어 한 번에 전부 검사한다.
하나라도 놓치면 실패로 보고하고, 기능 강화 후 전체를 다시 검사해야 한다.

변수 목록:
  V1  정상 등록 + 스냅샷 기준 해시 저장 + 변동성(고) 기본 유효기간 7일 적용
  V2  근거 본문 실질 변경 → 해시 diff로 '변경' 탐지 (종료 코드 1)
  V3  공백만 변경 → 정규화 해시 동일로 오탐 없음 (정상 유지)
  V4  만료 경계: valid_until 당일은 유효, 다음 날 만료 탐지
  V5  근거 파일 삭제 → 링크 사망 탐지
  V6  DOI 철회 연동: hunter 모킹 깨끗함(0) → 철회(1) 전이 탐지
  V7  네트워크 실패 우아 처리: 크래시 없이 판정불가(exit 3), 기준 해시 보존,
      HTTP 상태 분류(404=사망, 500=판정불가) 정확성
  V8  영향 보고서 경고 목록 정확성: 경고 보고서만, 정상 보고서 제외, 사유 정확
  V9  재현성 캡슐 봉인 + 변조 탐지 (verify 통과 → 1글자 변조 시 실패)
  V10 입력 무결성 방어: 중복 등록·잘못된 등급/날짜·빈 주장·없는 ID 전부 exit 2

실행: python3 test_composite.py
종료 코드: 0 = 10/10 통과, 1 = 하나라도 실패
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
WT = HERE / "watchtower.py"
PY = sys.executable

sys.path.insert(0, str(HERE))
import watchtower as wt_mod  # noqa: E402  (HTTP 분류 단위 검사용)

RESULTS = []  # (변수, 통과여부, 상세)


def record(var, ok, detail):
    RESULTS.append((var, ok, detail))
    mark = "PASS" if ok else "FAIL"
    print(f"  [{mark}] {var}: {detail}")
    return ok


def run(db, *argv):
    cmd = [PY, str(WT), "--db", str(db)] + [str(a) for a in argv]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return proc.returncode, proc.stdout, proc.stderr


def show_json(db, cid):
    code, out, err = run(db, "show", cid, "--json")
    assert code == 0, f"show 실패: {err}"
    return json.loads(out)


def main():
    print("=== Claim Watchtower 복합 검사 (변수 10종 단일 시나리오) ===")
    with tempfile.TemporaryDirectory(prefix="watchtower-composite-") as td:
        tmp = Path(td)
        db = tmp / "watchtower.db"

        # 근거 파일 준비
        ev = {}
        for name in ["ev1", "ev2", "ev3", "ev4", "ev5", "ev6", "ev7"]:
            p = tmp / f"{name}.txt"
            p.write_text(f"{name} 근거 본문: 핵심 수치는 42이며 출처는 공식 통계이다.\n",
                         encoding="utf-8")
            ev[name] = p

        # hunter 모킹 파일 (철회 없음 / 철회 있음)
        mock_clean = tmp / "mock_clean.json"
        mock_clean.write_text(json.dumps({
            "crossref": {"title": ["Sample Paper"]},
            "openalex": {"title": "Sample Paper", "is_retracted": False},
        }), encoding="utf-8")
        mock_retracted = tmp / "mock_retracted.json"
        mock_retracted.write_text(json.dumps({
            "crossref": {"title": ["Sample Paper"],
                         "update-to": [{"type": "retraction", "DOI": "10.0000/retract-notice"}]},
            "openalex": {"title": "Sample Paper", "is_retracted": True},
        }), encoding="utf-8")

        NOW = "2026-12-16"

        def register(claim, report, volatility="중", ev_file=None, url=None,
                     doi=None, valid_days=None, valid_until=None, now=NOW):
            argv = ["register", "--claim", claim, "--report", report,
                    "--volatility", volatility, "--now", now]
            if ev_file:
                argv += ["--evidence-file", str(ev_file)]
            if url:
                argv += ["--url", url]
            if doi:
                argv += ["--doi", doi]
            if valid_days is not None:
                argv += ["--valid-days", str(valid_days)]
            if valid_until:
                argv += ["--valid-until", valid_until]
            return run(db, *argv)

        # ---- 시나리오 등록 -------------------------------------------------
        code, out, err = register("주장1: 핵심 수치는 42이다", "보고서A",
                                  volatility="고", ev_file=ev["ev1"])
        assert code == 0, f"C1 등록 실패: {err}{out}"
        c1 = 1
        code, out, err = register("주장2: 시장 점유율은 상승 중이다", "보고서A",
                                  ev_file=ev["ev2"], valid_days=30)
        assert code == 0, f"C2 등록 실패: {err}{out}"
        c2 = 2
        code, out, err = register("주장3: 정책 효과는 유지되고 있다", "보고서B",
                                  volatility="저", ev_file=ev["ev3"], valid_days=30)
        assert code == 0, f"C3 등록 실패: {err}{out}"
        c3 = 3
        code, out, err = register("주장4: 분기 실적은 잠정치이다", "보고서B",
                                  ev_file=ev["ev4"], valid_until="2026-12-20")
        assert code == 0, f"C4 등록 실패: {err}{out}"
        c4 = 4
        code, out, err = register("주장5: 자료는 아카이브에 보존된다", "보고서C",
                                  ev_file=ev["ev5"], valid_days=30)
        assert code == 0, f"C5 등록 실패: {err}{out}"
        c5 = 5
        code, out, err = register("주장6: 논문 결과는 효과를 입증한다", "보고서C",
                                  ev_file=ev["ev6"], doi="10.0000/sample.123",
                                  valid_days=30)
        assert code == 0, f"C6 등록 실패: {err}{out}"
        c6 = 6
        code, out, err = register("주장7: 기준 지표는 안정적이다", "보고서D",
                                  ev_file=ev["ev7"], valid_days=30)
        assert code == 0, f"C7 등록 실패: {err}{out}"
        c7 = 7
        # 네트워크 실패 주장: 닫힌 포트(연결 거부)
        code8, out8, err8 = register("주장8: 외부 페이지 수치를 인용한다", "보고서D",
                                     url="http://127.0.0.1:9/unreachable", valid_days=30)
        c8 = 8

        # ---- V1: 정상 등록 + 기준 해시 + 변동성 기본 TTL -------------------
        d1 = show_json(db, c1)
        v1_ok = (
            d1["baseline_hash"] and len(d1["baseline_hash"]) == 64
            and d1["status"] == "ok"
            and d1["valid_until"] == "2026-12-23"  # 12-16 + 고(7일)
            and len(d1["snapshots"]) >= 1 and d1["snapshots"][0]["is_baseline"] == 1
        )
        record("V1 정상등록·기준해시·고등급 기본유효7일", bool(v1_ok),
               f"baseline={str(d1['baseline_hash'])[:16]}…, valid_until={d1['valid_until']}, status={d1['status']}")

        # 초기 전체 검사: C6는 깨끗한 철회 모킹으로 정상 확인
        code, out, err = run(db, "check", c6, "--now", NOW,
                             "--hunter-mock-file", str(mock_clean))
        d6_before = show_json(db, c6)
        v6_clean_ok = (code == 0 and d6_before["status"] == "ok")

        # ---- V3: 공백만 변경 → 오탐 없음 ----------------------------------
        ev["ev3"].write_text("\n\n  ev3 근거 본문:   핵심 수치는 42이며\n\n출처는 공식 통계이다.  \n\n",
                             encoding="utf-8")
        code3, out3, err3 = run(db, "check", c3, "--now", NOW)
        d3 = show_json(db, c3)
        record("V3 공백변경 오탐없음", code3 == 0 and d3["status"] == "ok",
               f"exit={code3}, status={d3['status']} (정규화 해시 동일)")

        # ---- V2: 실질 변경 → 변경 탐지 ------------------------------------
        ev["ev2"].write_text("ev2 근거 본문: 핵심 수치는 17로 정정되었으며 출처는 공식 통계이다.\n",
                             encoding="utf-8")
        code2, out2, err2 = run(db, "check", c2, "--now", NOW)
        d2 = show_json(db, c2)
        hash_results = [v["result"] for v in d2["verification_log"] if v["check_type"] == "hash"]
        record("V2 본문변경 해시diff 탐지",
               code2 == 1 and d2["status"] == "changed" and "changed" in hash_results,
               f"exit={code2}, status={d2['status']}, hash결과={hash_results}")

        # ---- V4: 만료 경계 --------------------------------------------------
        code4a, _, _ = run(db, "check", c4, "--now", "2026-12-20")
        d4a = show_json(db, c4)
        code4b, _, _ = run(db, "check", c4, "--now", "2026-12-21")
        d4b = show_json(db, c4)
        record("V4 만료경계(당일유효·다음날만료)",
               code4a == 0 and d4a["status"] == "ok" and code4b == 1 and d4b["status"] == "expired",
               f"12-20: exit={code4a}/{d4a['status']}, 12-21: exit={code4b}/{d4b['status']}")

        # ---- V5: 링크 사망 --------------------------------------------------
        ev["ev5"].unlink()
        code5, out5, err5 = run(db, "check", c5, "--now", NOW)
        d5 = show_json(db, c5)
        record("V5 링크사망 탐지", code5 == 1 and d5["status"] == "dead",
               f"exit={code5}, status={d5['status']}")

        # ---- V6: 철회 연동 전이 --------------------------------------------
        code6, out6, err6 = run(db, "check", c6, "--now", NOW,
                                "--hunter-mock-file", str(mock_retracted))
        d6 = show_json(db, c6)
        retr_results = [v["result"] for v in d6["verification_log"] if v["check_type"] == "retraction"]
        record("V6 철회연동(hunter 깨끗함→철회)",
               v6_clean_ok and code6 == 1 and d6["status"] == "retracted"
               and retr_results == ["clean", "retracted"],
               f"깨끗함단계 exit0={v6_clean_ok}, 철회단계 exit={code6}, status={d6['status']}, retraction로그={retr_results}")

        # ---- V7: 네트워크 실패 우아 처리 ------------------------------------
        code7, out7, err7 = run(db, "check", c8, "--now", NOW)
        d8 = show_json(db, c8)
        cls_ok = (wt_mod.classify_http_status(404) == "dead"
                  and wt_mod.classify_http_status(410) == "dead"
                  and wt_mod.classify_http_status(500) == "inconclusive"
                  and wt_mod.classify_http_status(403) == "inconclusive"
                  and wt_mod.classify_http_status(200) == "ok")
        no_traceback = "Traceback" not in (out7 + err7 + out8 + err8)
        record("V7 네트워크실패 우아처리",
               code8 == 0 and code7 == 3 and d8["status"] == "inconclusive"
               and d8["baseline_hash"] is None and no_traceback and cls_ok,
               f"등록 exit={code8}(크래시없음), 검사 exit={code7}, status={d8['status']}, "
               f"기준해시없음유지={d8['baseline_hash'] is None}, HTTP분류정확={cls_ok}")

        # 정상 주장 재확인 (보고서D의 C7은 계속 정상이어야 함)
        code_c7, _, _ = run(db, "check", c7, "--now", NOW)
        code_c1, _, _ = run(db, "check", c1, "--now", "2026-12-21")

        # ---- V8: 영향 보고서 경고 목록 ---------------------------------------
        wjson = tmp / "warnings.json"
        codew, outw, errw = run(db, "warnings", "--now", "2026-12-21",
                                "--format", "json", "--output", str(wjson))
        wdata = json.loads(wjson.read_text(encoding="utf-8"))
        affected = {r["report"]: r["claims"] for r in wdata["affected_reports"]}
        def reasons_of(report, cid):
            for c in affected.get(report, []):
                if c["claim_id"] == cid:
                    return {x["result"] for x in c["reasons"]}
            return set()
        v8_ok = (
            codew == 1
            and set(affected.keys()) == {"보고서A", "보고서B", "보고서C"}
            and reasons_of("보고서A", c2) == {"changed"}
            and reasons_of("보고서B", c4) == {"expired"}
            and reasons_of("보고서C", c5) == {"dead"}
            and reasons_of("보고서C", c6) == {"retracted"}
            and all(c["claim_id"] != c7 for claims in affected.values() for c in claims)
            and all(c["claim_id"] != c1 for claims in affected.values() for c in claims)
            and all(c["claim_id"] != c3 for claims in affected.values() for c in claims)
        )
        incon_ids = {c["claim_id"] for c in wdata["inconclusive_claims"]}
        v8_ok = v8_ok and c8 in incon_ids and code_c7 == 0 and code_c1 == 0
        record("V8 영향보고서 경고목록 정확성", bool(v8_ok),
               f"exit={codew}, 경고보고서={sorted(affected.keys())}, "
               f"A사유={reasons_of('보고서A', c2)}, B사유={reasons_of('보고서B', c4)}, "
               f"C사유={reasons_of('보고서C', c5)}/{reasons_of('보고서C', c6)}, 판정불가목록={sorted(incon_ids)}")

        # ---- V9: 캡슐 봉인 + 변조 탐지 --------------------------------------
        cap_base = tmp / "capsule-all"
        codec, outc, errc = run(db, "capsule", "--now", "2026-12-21",
                                "--output", str(cap_base), "--format", "both")
        cap_json = tmp / "capsule-all.json"
        cap_md = tmp / "capsule-all.md"
        codev, outv, errv = run(db, "verify-capsule", str(cap_json))
        cap_data = json.loads(cap_json.read_text(encoding="utf-8"))
        md_text = cap_md.read_text(encoding="utf-8")
        has_log = all(len(it["verification_log"]) > 0 for it in cap_data["claims"]
                      if it["claim"]["id"] in (c2, c4, c5, c6))
        has_hash = all(it["claim"]["baseline_hash"] for it in cap_data["claims"]
                       if it["claim"]["id"] in (c1, c2, c3, c4, c5, c6, c7))
        # 변조: 주장 본문 1글자 변경
        tampered = json.loads(cap_json.read_text(encoding="utf-8"))
        tampered["claims"][0]["claim"]["claim_text"] += " (조작)"
        cap_tampered = tmp / "capsule-tampered.json"
        cap_tampered.write_text(json.dumps(tampered, ensure_ascii=False), encoding="utf-8")
        codet, outt, errt = run(db, "verify-capsule", str(cap_tampered))
        record("V9 캡슐봉인·변조탐지",
               codec == 0 and codev == 0 and codet == 1 and has_log and has_hash
               and cap_data["capsule_hash"] in md_text and cap_data["claim_count"] == 8,
               f"생성 exit={codec}, 검증 exit={codev}, 변조검증 exit={codet}, "
               f"주장수={cap_data['claim_count']}, 해시포함={has_hash}, 로그포함={has_log}, "
               f"봉인해시={cap_data['capsule_hash'][:16]}…")

        # ---- V10: 입력 무결성 방어 ------------------------------------------
        checks10 = []
        c_dup, _, _ = register("주장1: 핵심 수치는 42이다", "보고서A",
                               volatility="고", ev_file=ev["ev1"])
        checks10.append(("중복등록", c_dup == 2))
        c_vol, _, _ = register("새 주장", "보고서A", volatility="최고", ev_file=ev["ev1"])
        checks10.append(("잘못된등급", c_vol == 2))
        c_date, _, _ = register("새 주장2", "보고서A", ev_file=ev["ev1"],
                                valid_until="2026-13-40")
        checks10.append(("잘못된날짜", c_date == 2))
        c_empty, _, _ = run(db, "register", "--claim", "   ", "--report", "보고서A",
                            "--evidence-file", str(ev["ev1"]))
        checks10.append(("빈주장", c_empty == 2))
        c_noid, _, _ = run(db, "check", "9999")
        checks10.append(("없는ID검사", c_noid == 2))
        c_nocap, _, _ = run(db, "capsule", "9999", "--output", str(tmp / "nope"))
        checks10.append(("없는ID캡슐", c_nocap == 2))
        c_nourl, _, _ = run(db, "register", "--claim", "근거 없는 주장", "--report", "보고서A")
        checks10.append(("근거없음", c_nourl == 2))
        v10_ok = all(ok for _, ok in checks10)
        record("V10 입력무결성 방어(exit2)", v10_ok,
               ", ".join(f"{n}={'OK' if ok else 'FAIL'}" for n, ok in checks10))

        # ---- 요약 ------------------------------------------------------------
        passed = sum(1 for _, ok, _ in RESULTS if ok)
        print(f"\n=== 복합 검사 결과: {passed}/{len(RESULTS)} 통과 ===")
        for var, ok, detail in RESULTS:
            print(f"  {'PASS' if ok else 'FAIL'}  {var}")
        if passed == len(RESULTS) == 10:
            print("판정: 전 변수 통과 — 강화 프로토콜 충족")
            return 0
        print("판정: 실패 변수 있음 — 기능 강화 후 전체 재검사 필요")
        return 1


if __name__ == "__main__":
    sys.exit(main())
