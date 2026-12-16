#!/usr/bin/env python3
"""약속 채권 원장 복합 검사 — 변수 10종을 하나의 시나리오에 넣어 한 번에 전부 걸러낸다.

루안 강화 검수 프로토콜: 하나라도 놓치면 기능 강화 후 전체 재검사.
변수:
 V1 강한 약속 탐지(채무자·기한·높음 확신)   V2 낮은 확신→확인 질문 분리
 V3 부정 약속(하지 않기로) 취소 처리        V4 과거 완료문 제외
 V5 무효 날짜 거부(2026-13-40)             V6 중복 인용 병합
 V7 증거(파일 실존+임무 대장) 이행 판정     V8 기한 초과·증거 없음→미이행
 V9 리마인드 단계(D-3/D-1/D-Day/예정)       V10 agenda 연동+실제 MEMORY.md 스캔(기준일 오인 방지)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger.py"
TODAY = "2026-12-16"
results: list[tuple[str, bool, str]] = []


def check(var: str, ok: bool, detail: str) -> None:
    results.append((var, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {var}: {detail}")


def run(*args: str, cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(LEDGER), *args], cwd=cwd,
                          capture_output=True, text=True, timeout=120)


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ev_dir = tmp / "evidence"; ev_dir.mkdir()
        done_report = ev_dir / "done-report.md"
        done_report.write_text("# 산출물\n제출 완료 보고서 본문이다.\n", encoding="utf-8")
        draft = tmp / "mission-draft.md"
        draft.write_text("# 회의록 초안 — 임무 기록 도구 제작\n", encoding="utf-8")

        doc1 = tmp / "doc1.md"
        doc1.write_text("\n".join([
            "# 회의 기록",
            "- 루카는 2026-12-19까지 탐험 보고서를 제출하기로 했다.",                    # V1/V9 D-3
            "- 루안은 2026-12-17까지 충전 한도를 정하기로 했다.",                        # V9 D-1
            "- 루카는 2026-12-16까지 회의록을 게시하기로 했다.",                         # V9 D-Day
            "- 루카는 2026-12-25까지 연말 정리를 하기로 했다.",                          # V9 예정
            "- 루카는 2026-12-10까지 자료 백업을 완료하기로 했다.",                      # V8 초과
            "- 루안은 2026-13-40까지 지갑 설정을 하기로 했다.",                          # V5 무효 날짜
            "- 가능하면 언젠가 음악 도구 도입을 검토해볼 제안이 있다.",                  # V2 낮음
            "- Dropbox는 연결하지 않기로 했다.",                                        # V3 부정
            "- 캐릭터 시트 62장을 완성했다.",                                            # V4 완료문
            f"- 루카는 2026-12-15까지 `{done_report}` 산출물을 제출하기로 했다.",        # V7 파일 증거
            "- 루카는 2026-12-14까지 임무 기록 도구 제작을 마무리하기로 했다.",          # V7 임무 대장 증거
        ]) + "\n", encoding="utf-8")
        doc2 = tmp / "doc2.md"
        doc2.write_text("- 루카는 2026-12-19까지 탐험 보고서를 제출하기로 했다.\n", encoding="utf-8")  # V6 중복

        agenda = tmp / "agenda.json"
        agenda.write_text(json.dumps({"items": [
            {"id": 1, "title": "Shop Pay 연결 마무리", "description": "연결 승인을 기다리는 중",
             "status": "pending", "owner": "루안", "due": ""},
            {"id": 2, "title": "완료된 안건", "description": "이미 끝난 일",
             "status": "done", "owner": "루카", "due": "2026-12-01", "done_at": "2026-12-02"},
        ]}, ensure_ascii=False), encoding="utf-8")  # V10

        missions = tmp / "missions.jsonl"
        missions.write_text(json.dumps({
            "id": "m1", "title": "임무 기록 도구 제작",
            "summary": "임무 기록 도구 제작을 마쳤다.", "status": "draft",
            "draft_path": str(draft)}, ensure_ascii=False) + "\n", encoding="utf-8")

        memory = Path.home() / "MEMORY.md"  # V10 실제 입력
        db, js = tmp / "ledger.db", tmp / "ledger.json"
        r = run("scan", str(doc1), str(doc2), str(agenda), str(memory),
                "--today", TODAY, "--db", str(db), "--json", str(js), cwd=tmp)
        assert r.returncode == 0, f"scan 실패: {r.stdout} {r.stderr}"
        print(r.stdout.strip())
        r = run("judge", "--today", TODAY, "--db", str(db), "--json", str(js),
                "--missions", str(missions), "--evidence", str(ev_dir), cwd=tmp)
        assert r.returncode in (0, 1), f"judge 실패: {r.stdout} {r.stderr}"
        print(r.stdout.strip())
        out_md = tmp / "reminders.md"
        r = run("remind", "--today", TODAY, "--db", str(db), "--out", str(out_md), cwd=tmp)
        assert r.returncode in (0, 1), f"remind 실패: {r.stdout} {r.stderr}"

        rows = json.loads(js.read_text(encoding="utf-8"))["commitments"]
        rep = json.loads((tmp / "reminders.json").read_text(encoding="utf-8"))

        def find(sub: str, src: str | None = None):
            return [x for x in rows if sub in x["quote"] and (src is None or src in x["source_file"])]

        # V1
        v1 = find("탐험 보고서를 제출하기로")
        check("V1 강한 약속 탐지", len(v1) == 1 and v1[0]["debtor"] == "루카"
              and v1[0]["deadline"] == "2026-12-19" and v1[0]["confidence"] == "높음",
              f"건수={len(v1)} 채무자={v1[0]['debtor'] if v1 else '-'} 기한={v1[0]['deadline'] if v1 else '-'} 확신={v1[0]['confidence'] if v1 else '-'}")
        # V2
        low = find("음악 도구 도입")
        in_q = any("음악 도구" in q["quote"] for q in rep["confirmation_questions"])
        in_rem = any("음악 도구" in x["quote"] for b in rep["buckets"].values() for x in b)
        check("V2 낮은 확신 분리", bool(low) and low[0]["confidence"] == "낮음" and in_q and not in_rem
              and low[0]["verdict"] == "판정불가",
              f"확신={low[0]['confidence'] if low else '-'} 확인질문={in_q} 리마인드포함={in_rem}")
        # V3
        neg = find("연결하지 않기로", "doc1")
        neg_rem = any("Dropbox" in x["quote"] for b in rep["buckets"].values() for x in b)
        check("V3 부정 약속 취소", bool(neg) and neg[0]["status"] == "cancelled" and not neg_rem,
              f"상태={neg[0]['status'] if neg else '-'} 리마인드포함={neg_rem}")
        # V4
        check("V4 과거 완료문 제외", not find("캐릭터 시트 62장을 완성했다"),
              f"완료문 등록 건수={len(find('캐릭터 시트 62장을 완성했다'))}")
        # V5
        inv = find("2026-13-40")
        check("V5 무효 날짜 거부", bool(inv) and inv[0]["deadline"] is None
              and any("무효한 날짜" in s for s in inv[0]["signals"]) and inv[0]["verdict"] == "판정불가",
              f"기한={inv[0]['deadline'] if inv else '-'} 신호={inv[0]['signals'] if inv else '-'}")
        # V6
        check("V6 중복 병합", len(v1) == 1 and bool(v1[0].get("also_in")),
              f"탐험 보고서 건수={len(v1)} also_in={v1[0].get('also_in') if v1 else '-'}")
        # V7
        ev_file = find("산출물을 제출하기로")
        ev_mission = find("임무 기록 도구 제작을 마무리하기로")
        check("V7 증거 이행 판정", bool(ev_file) and ev_file[0]["verdict"] == "이행"
              and bool(ev_mission) and ev_mission[0]["verdict"] == "이행",
              f"파일증거={ev_file[0]['evidence'] if ev_file else '-'} 임무증거={ev_mission[0]['evidence'] if ev_mission else '-'}")
        # V8
        over = find("자료 백업을 완료하기로")
        check("V8 초과 미이행", bool(over) and over[0]["verdict"] == "미이행"
              and any("자료 백업" in x["quote"] for x in rep["buckets"].get("초과", [])),
              f"판정={over[0]['verdict'] if over else '-'} 초과버킷={[x['id'] for x in rep['buckets'].get('초과', [])]}")
        # V9
        def bucket_of(sub: str):
            for name, items in rep["buckets"].items():
                if any(sub in x["quote"] for x in items):
                    return name
            return None
        b = {k: bucket_of(k) for k in ["탐험 보고서", "충전 한도", "회의록을 게시", "연말 정리"]}
        check("V9 리마인드 단계", b["탐험 보고서"] == "D-3 이내" and b["충전 한도"] == "D-1"
              and b["회의록을 게시"] == "D-Day" and b["연말 정리"] == "예정(3일 초과)",
              f"버킷={b}")
        # V10
        ag = find("Shop Pay 연결 마무리", "agenda")
        ag_done = find("완료된 안건", "agenda")
        mem = find("Shop Pay 연결 승인을 기다리는 중", "MEMORY")
        check("V10 agenda+실제 MEMORY 연동", bool(ag) and ag[0]["debtor"] == "루안" and ag[0]["verdict"] == "판정불가"
              and bool(ag_done) and ag_done[0]["verdict"] == "이행"
              and bool(mem) and mem[0]["debtor"] == "루안" and mem[0]["deadline"] is None and mem[0]["confidence"] == "높음",
              f"agenda={[(x['debtor'], x['verdict']) for x in ag + ag_done]} MEMORY ShopPay={[(x['debtor'], x['deadline'], x['confidence']) for x in mem]}")

    passed = sum(1 for _, ok, _ in results if ok)
    print(f"\n복합 검사 결과: {passed}/{len(results)} 통과")
    return 0 if passed == len(results) == 10 else 1


if __name__ == "__main__":
    raise SystemExit(main())
