#!/usr/bin/env python3
"""
test_composite.py — 루루 크루 운영·지원부 강화 검수 복합 테스트

agenda_tracker.py와 mission_gate.py에 대해 프로그램별 테스트 변수 10가지를
하나의 복합 문제(테스트 세트)로 묶어 한 번의 실행으로 전부 검사한다.
정상 케이스(통과해야 하는 것)를 함께 섞어 오탐이 없는지도 확인한다.

- 실데이터(data/agenda.json, data/missions.json)는 건드리지 않는다.
  모든 실행은 임시 디렉터리의 분리 DB(--db)를 쓴다.
- 종료 코드: 전부 통과 0, 하나라도 실패 1.

사용법:
  python3 test_composite.py            # 전체 검사
  python3 test_composite.py --verbose  # 실패 상세 출력 확대
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
AGENDA = BASE / "agenda_tracker.py"
GATE = BASE / "mission_gate.py"
REAL_AGENDA = BASE / "data" / "agenda.json"
REAL_MISSIONS = BASE / "data" / "missions.json"

RESULTS = []  # (program, var_id, name, passed, details list)
VERBOSE = False


def snapshot(path: Path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(script: Path, db: Path, *args):
    cmd = [sys.executable, str(script), "--db", str(db), *args]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def record(program, var_id, name, checks):
    """checks: list of (label, ok, detail)"""
    failed = [(label, detail) for label, ok, detail in checks if not ok]
    passed = not failed
    RESULTS.append((program, var_id, name, passed, failed, checks))
    mark = "PASS" if passed else "FAIL"
    print(f"[{var_id}] {mark} {name} ({len(checks) - len(failed)}/{len(checks)} 하위검사)")
    for label, detail in failed:
        print(f"      ✗ {label}: {detail}")
    if VERBOSE and passed:
        for label, ok, detail in checks:
            print(f"      ✓ {label}")
    return passed


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def fresh(tmp: Path, name: str) -> Path:
    p = tmp / name
    if p.exists():
        p.unlink()
    return p


# ---------------------------------------------------------------- agenda ---

def agenda_valid_item(**over):
    it = {
        "id": 1, "title": "정상 안건", "description": "", "status": "pending",
        "priority": "normal", "owner": "", "due": "", "tags": [], "notes": [],
        "created_at": "2026-12-16T10:00:00+09:00",
        "updated_at": "2026-12-16T10:00:00+09:00", "done_at": "",
    }
    it.update(over)
    return it


def test_agenda(tmp: Path):
    print("\n=== agenda_tracker.py 복합 검사 (변수 10) ===")

    # A1: 없는 ID update/done 거부
    db = fresh(tmp, "a1.json")
    run(AGENDA, db, "add", "있는 안건")
    rc1, o1, e1 = run(AGENDA, db, "update", "999", "--status", "blocked")
    rc2, o2, e2 = run(AGENDA, db, "done", "999")
    rc3, o3, e3 = run(AGENDA, db, "update", "2", "--note", "x")
    data = load_json(db)
    record("agenda", "A1", "없는 ID update/done 거부 (종료 1, 데이터 불변)", [
        ("update 999 종료 1", rc1 == 1, f"rc={rc1}"),
        ("done 999 종료 1", rc2 == 1, f"rc={rc2}"),
        ("update 2(없음) 종료 1", rc3 == 1, f"rc={rc3}"),
        ("오류 메시지 존재", "찾을 수 없습니다" in (e1 + e2 + e3), f"stderr={e1!r}"),
        ("기존 안건 불변", len(data["items"]) == 1 and data["items"][0]["status"] == "pending",
         f"items={data['items']}"),
    ])

    # A2: 빈 제목 거부
    db = fresh(tmp, "a2.json")
    rc1, o1, e1 = run(AGENDA, db, "add", "")
    rc2, o2, e2 = run(AGENDA, db, "add", "   ")
    rc3, o3, e3 = run(AGENDA, db, "add", "정상 안건")
    rc4, o4, e4 = run(AGENDA, db, "update", "1", "--title", "  ")
    data = load_json(db)
    record("agenda", "A2", "빈 제목·공백 제목 add/update 거부 (정상 제목은 허용)", [
        ("add '' 거부", rc1 == 1, f"rc={rc1} out={o1!r}"),
        ("add '   ' 거부", rc2 == 1, f"rc={rc2} out={o2!r}"),
        ("정상 add 허용(오탐 없음)", rc3 == 0, f"rc={rc3} err={e3!r}"),
        ("update --title '  ' 거부", rc4 == 1, f"rc={rc4} out={o4!r}"),
        ("안건 1건만 존재·제목 불변", len(data["items"]) == 1 and data["items"][0]["title"] == "정상 안건",
         f"items={[(i['id'], i['title']) for i in data['items']]}"),
    ])

    # A3: 중복 등록 거부
    db = fresh(tmp, "a3.json")
    rc1, _, _ = run(AGENDA, db, "add", "중복 안건")
    rc2, o2, e2 = run(AGENDA, db, "add", "중복 안건")
    rc3, _, _ = run(AGENDA, db, "add", "  중복 안건  ")
    rc4, _, _ = run(AGENDA, db, "add", "다른 안건")
    rc5, _, _ = run(AGENDA, db, "update", "2", "--title", "중복 안건")
    run(AGENDA, db, "done", "1")
    rc6, _, e6 = run(AGENDA, db, "add", "중복 안건")
    data = load_json(db)
    open_titles = [i["title"] for i in data["items"] if i["status"] != "done"]
    record("agenda", "A3", "미완료 중복 제목 등록·수정 거부 (완료 후 재등록은 허용)", [
        ("최초 등록 허용", rc1 == 0, f"rc={rc1}"),
        ("동일 제목 재등록 거부", rc2 == 1, f"rc={rc2} out={o2!r}"),
        ("공백 포함 동일 제목 거부", rc3 == 1, f"rc={rc3}"),
        ("다른 제목 허용(오탐 없음)", rc4 == 0, f"rc={rc4}"),
        ("update로 중복 제목 변경 거부", rc5 == 1, f"rc={rc5}"),
        ("완료 후 동일 제목 재등록 허용(오탐 없음)", rc6 == 0, f"rc={rc6} err={e6!r}"),
        ("미완료 제목 중복 없음", len(open_titles) == len(set(open_titles)), f"open={open_titles}"),
    ])

    # A4: 잘못된 상태·우선순위·기한 거부
    db = fresh(tmp, "a4.json")
    rc1, _, _ = run(AGENDA, db, "add", "x", "--priority", "urgent")
    rc2, _, _ = run(AGENDA, db, "add", "x", "--due", "2026-13-40")
    rc3, _, _ = run(AGENDA, db, "add", "x", "--due", "내일")
    rc4, _, _ = run(AGENDA, db, "add", "x", "--due", "2026-02-30")
    rc5, _, e5 = run(AGENDA, db, "add", "정상 기한", "--due", "2026-12-20")
    rc6, _, _ = run(AGENDA, db, "update", "1", "--status", "weird")
    rc7, _, _ = run(AGENDA, db, "update", "1", "--due", "2026/12/20")
    rc8, _, _ = run(AGENDA, db, "update", "1", "--due", "")
    data = load_json(db)
    record("agenda", "A4", "잘못된 우선순위·상태·기한(형식/실존 날짜) 거부", [
        ("--priority urgent 거부(2)", rc1 == 2, f"rc={rc1}"),
        ("--due 2026-13-40 거부", rc2 == 1, f"rc={rc2}"),
        ("--due '내일' 거부", rc3 == 1, f"rc={rc3}"),
        ("--due 2026-02-30 거부", rc4 == 1, f"rc={rc4}"),
        ("정상 기한 허용(오탐 없음)", rc5 == 0, f"rc={rc5} err={e5!r}"),
        ("--status weird 거부(2)", rc6 == 2, f"rc={rc6}"),
        ("update --due 2026/12/20 거부", rc7 == 1, f"rc={rc7}"),
        ("update --due ''(기한 삭제) 허용", rc8 == 0 and data["items"][0]["due"] == "",
         f"rc={rc8} due={data['items'][0]['due']!r}"),
        ("잘못된 입력으로 안건이 늘지 않음", len(data["items"]) == 1, f"n={len(data['items'])}"),
    ])

    # A5: done 후 목록 제외/필터
    db = fresh(tmp, "a5.json")
    run(AGENDA, db, "add", "끝낼 안건")
    run(AGENDA, db, "add", "남을 안건")
    rc0, _, _ = run(AGENDA, db, "done", "1")
    rc1, o1, _ = run(AGENDA, db, "list")
    rc2, o2, _ = run(AGENDA, db, "list", "--all")
    rc3, o3, _ = run(AGENDA, db, "list", "--status", "done")
    rc4, o4, _ = run(AGENDA, db, "list", "--status", "pending")
    record("agenda", "A5", "done 후 기본 list 제외, --all/상태 필터 정확", [
        ("done 성공", rc0 == 0, f"rc={rc0}"),
        ("기본 list에서 완료 제외", rc1 == 0 and "끝낼 안건" not in o1 and "남을 안건" in o1, f"out={o1!r}"),
        ("--all에 완료 포함", rc2 == 0 and "끝낼 안건" in o2 and "남을 안건" in o2, f"out={o2!r}"),
        ("--status done은 완료만", rc3 == 0 and "끝낼 안건" in o3 and "남을 안건" not in o3, f"out={o3!r}"),
        ("--status pending은 대기만", rc4 == 0 and "남을 안건" in o4 and "끝낼 안건" not in o4, f"out={o4!r}"),
    ])

    # A6: update 변경 없음 거부 / 정상 update 반영
    db = fresh(tmp, "a6.json")
    run(AGENDA, db, "add", "수정 대상")
    rc1, o1, e1 = run(AGENDA, db, "update", "1")
    rc2, _, e2 = run(AGENDA, db, "update", "1", "--status", "in_progress", "--note", "진행 메모")
    data = load_json(db)
    it = data["items"][0]
    record("agenda", "A6", "변경 없는 update 거부, 정상 update·메모 반영", [
        ("옵션 없는 update 거부", rc1 == 1, f"rc={rc1} out={o1!r}"),
        ("상태+메모 update 허용", rc2 == 0, f"rc={rc2} err={e2!r}"),
        ("상태 반영", it["status"] == "in_progress", f"status={it['status']}"),
        ("메모 기록", bool(it["notes"]) and it["notes"][-1]["text"] == "진행 메모", f"notes={it['notes']}"),
        ("updated_at 존재", bool(it["updated_at"]), f"updated_at={it['updated_at']!r}"),
    ])

    # A7: 깨진 JSON(문법 오류)
    db = fresh(tmp, "a7.json")
    db.write_text("{깨진 json,,,", encoding="utf-8")
    before = db.read_text(encoding="utf-8")
    rc1, o1, e1 = run(AGENDA, db, "list")
    rc2, o2, e2 = run(AGENDA, db, "add", "x")
    record("agenda", "A7", "문법이 깨진 JSON 거부 (종료 1, traceback 없음, 파일 불변)", [
        ("list 종료 1", rc1 == 1, f"rc={rc1}"),
        ("add 종료 1", rc2 == 1, f"rc={rc2}"),
        ("traceback 없음", "Traceback" not in (o1 + e1 + o2 + e2), f"err={e1!r}"),
        ("오류 메시지 존재", "오류" in (e1 + e2), f"err={e1!r}"),
        ("파일 불변", db.read_text(encoding="utf-8") == before, "파일이 바뀜"),
    ])

    # A8: 구조 손상 JSON
    variants = {
        "필드 누락": {"next_id": 2, "items": [{"id": 1, "title": "x"}]},
        "잘못된 status 값": {"next_id": 2, "items": [agenda_valid_item(status="weird")]},
        "잘못된 priority 값": {"next_id": 2, "items": [agenda_valid_item(priority="urgent")]},
        "중복 ID": {"next_id": 3, "items": [agenda_valid_item(id=1), agenda_valid_item(id=1, title="다른")]},
        "next_id 불일치": {"next_id": 1, "items": [agenda_valid_item(id=1)]},
        "items가 리스트 아님": {"next_id": 1, "items": {"a": 1}},
        "잘못된 due 값": {"next_id": 2, "items": [agenda_valid_item(due="2026-99-99")]},
        "빈 제목 데이터": {"next_id": 2, "items": [agenda_valid_item(title="  ")]},
    }
    checks = []
    for label, payload in variants.items():
        db = fresh(tmp, "a8.json")
        db.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        rc, o, e = run(AGENDA, db, "list")
        checks.append((f"{label} 거부", rc == 1 and "Traceback" not in (o + e),
                       f"rc={rc} out={o[:120]!r} err={e[:200]!r}"))
    # 정상 구조는 허용 (오탐 없음)
    db = fresh(tmp, "a8-ok.json")
    db.write_text(json.dumps({"next_id": 2, "items": [agenda_valid_item()]}, ensure_ascii=False), encoding="utf-8")
    rc, o, e = run(AGENDA, db, "list")
    checks.append(("정상 구조 허용(오탐 없음)", rc == 0 and "정상 안건" in o, f"rc={rc} err={e!r}"))
    record("agenda", "A8", "구조 손상 JSON(필드·값·ID·next_id) 거부", checks)

    # A9: 브리핑 생성 정확성
    db = fresh(tmp, "a9.json")
    run(AGENDA, db, "add", "높음 안건", "--priority", "high")
    run(AGENDA, db, "add", "진행 안건")
    run(AGENDA, db, "update", "2", "--status", "in_progress")
    run(AGENDA, db, "add", "막힌 안건", "--priority", "low")
    run(AGENDA, db, "update", "3", "--status", "blocked")
    run(AGENDA, db, "add", "완료 안건")
    run(AGENDA, db, "done", "4")
    out = tmp / "briefing-test.md"
    rc1, o1, e1 = run(AGENDA, db, "briefing", "--date", "2026-12-17", "--out", str(out))
    md = out.read_text(encoding="utf-8") if out.exists() else ""
    rc2, o2, e2 = run(AGENDA, db, "briefing", "--date", "2026-13-01", "--stdout")
    rc3, o3, e3 = run(AGENDA, db, "briefing", "--stdout")
    focus = md.split("## 오늘 집중할 안건")[1].split("##")[0] if "## 오늘 집중할 안건" in md else ""
    done_sec = md.split("## 완료된 안건")[1] if "## 완료된 안건" in md else ""
    record("agenda", "A9", "브리핑 생성 정확성 (요약·섹션·날짜 검증)", [
        ("브리핑 파일 생성", rc1 == 0 and out.exists(), f"rc={rc1} err={e1!r}"),
        ("날짜 표기", "2026-12-17" in md, "날짜 없음"),
        ("요약: 전체 4건", "전체 안건: 4건" in md, md[:300]),
        ("요약: 남은 3건", "남은 안건: 3건" in md, md[:300]),
        ("요약: 우선순위 높음 1건", "우선순위 높음: 1건" in md, md[:300]),
        ("요약: 완료 1건", "완료: 1건" in md, md[:300]),
        ("집중 섹션에 높음 안건", "높음 안건" in focus, focus[:200]),
        ("완료 섹션에 완료 안건", "완료 안건" in done_sec, done_sec[:200]),
        ("잘못된 --date 거부", rc2 == 1, f"rc={rc2} out={o2[:100]!r}"),
        ("--stdout 정상(오탐 없음)", rc3 == 0 and "일일 브리핑" in o3, f"rc={rc3} err={e3!r}"),
    ])

    # A10: 정상 흐름 오탐 없음 (init·정렬·멱등·복귀)
    db = fresh(tmp, "a10.json")
    rc1, o1, e1 = run(AGENDA, db, "init")
    rc2, o2, e2 = run(AGENDA, db, "init")
    data = load_json(db)
    titles = [i["title"] for i in data["items"]]
    run(AGENDA, db, "add", "낮음 추가", "--priority", "low")
    run(AGENDA, db, "add", "높음 추가", "--priority", "high")
    rc3, o3, _ = run(AGENDA, db, "list")
    ids_in_order = []
    for line in o3.splitlines():
        if line.startswith("[") and "]" in line:
            try:
                ids_in_order.append(int(line.split("]")[0].strip("[")))
            except ValueError:
                pass
    data = load_json(db)
    by_id = {i["id"]: i for i in data["items"]}
    prio_seq = [by_id[i]["priority"] for i in ids_in_order if i in by_id]
    order = {"high": 0, "normal": 1, "low": 2}
    sorted_ok = prio_seq == sorted(prio_seq, key=lambda p: order[p])
    rc4, _, _ = run(AGENDA, db, "done", "1")
    d1 = load_json(db)["items"][0]["done_at"]
    rc5, _, _ = run(AGENDA, db, "done", "1")
    d2 = load_json(db)["items"][0]["done_at"]
    rc6, _, _ = run(AGENDA, db, "update", "1", "--status", "pending")
    it1 = load_json(db)["items"][0]
    record("agenda", "A10", "정상 흐름 오탐 없음 (init 3건·재init 방지·우선순위 정렬·done 멱등·복귀 시 done_at 초기화)", [
        ("init 성공·3건 등록", rc1 == 0 and len(titles) == 3, f"rc={rc1} titles={titles}"),
        ("초기 3건 제목 일치", titles == ["Shop Pay 연결 마무리",
                                        "여행 커넥터(Expedia·MyRealTrip·Klook) 재시도",
                                        "매일 Gmail 요약 설정 여부 결정"], f"titles={titles}"),
        ("재init 거부·중복 방지", rc2 == 1 and len(load_json(db)["items"]) >= 3, f"rc={rc2}"),
        ("우선순위 정렬 high>normal>low", sorted_ok, f"seq={prio_seq} ids={ids_in_order}"),
        ("done 성공·done_at 기록", rc4 == 0 and bool(d1), f"rc={rc4} done_at={d1!r}"),
        ("done 재호출 멱등", rc5 == 0 and d2 == d1, f"rc={rc5} d1={d1} d2={d2}"),
        ("done→pending 복귀", rc6 == 0 and it1["status"] == "pending", f"rc={rc6} status={it1['status']}"),
        ("복귀 시 done_at 초기화", it1["done_at"] == "", f"done_at={it1['done_at']!r}"),
    ])


# ------------------------------------------------------------------ gate ---

EXPECTED_COUNTS = {"image": 6, "code": 6, "records": 5, "info": 5, "music": 4, "ops": 5}


def test_gate(tmp: Path):
    print("\n=== mission_gate.py 복합 검사 (변수 10) ===")

    # M1: 미통과 시 보고 불가
    db = fresh(tmp, "m1.json")
    rc0, _, _ = run(GATE, db, "create", "--type", "image", "--title", "단체샷 검수")
    rc1, o1, _ = run(GATE, db, "status", "1")
    rc2, o2, _ = run(GATE, db, "show", "1")
    rc3, o3, _ = run(GATE, db, "report", "1", "--stdout")
    rc4, o4, _ = run(GATE, db, "check", "1", "img_open", "--by", "루카")
    data = load_json(db)
    item = [i for i in data["missions"][0]["checklist"] if i["item_id"] == "img_open"][0]
    record("gate", "M1", "미통과 항목 존재 시 보고 불가 (status/show/report/부분 check 모두 종료 1)", [
        ("create 성공", rc0 == 0, f"rc={rc0}"),
        ("status 보고 불가·종료 1", rc1 == 1 and "보고 불가" in o1, f"rc={rc1} out={o1!r}"),
        ("show 종료 1", rc2 == 1, f"rc={rc2}"),
        ("report 종료 1·미통과 표기", rc3 == 1 and "미통과" in o3, f"rc={rc3}"),
        ("부분 check 후에도 종료 1", rc4 == 1 and "보고 불가" in o4, f"rc={rc4} out={o4!r}"),
        ("부분 통과는 기록됨", item["passed"] is True, f"item={item}"),
    ])

    # M2: 전부 통과 시 보고 가능
    db = fresh(tmp, "m2.json")
    run(GATE, db, "create", "--type", "ops", "--title", "운영 임무")
    rc1, o1, _ = run(GATE, db, "check", "1", "--all", "--by", "루카")
    rc2, o2, _ = run(GATE, db, "status", "1")
    rc3, o3, _ = run(GATE, db, "show", "1")
    rc4, o4, _ = run(GATE, db, "report", "1", "--stdout")
    record("gate", "M2", "전부 통과 시 보고 가능 (종료 0)", [
        ("check --all 종료 0", rc1 == 0 and "보고 가능" in o1, f"rc={rc1} out={o1!r}"),
        ("status 종료 0", rc2 == 0 and "보고 가능" in o2, f"rc={rc2}"),
        ("show 종료 0", rc3 == 0, f"rc={rc3}"),
        ("report 종료 0·판정 문구", rc4 == 0 and "전 항목 통과" in o4, f"rc={rc4}"),
    ])

    # M3: 없는 임무 ID
    db = fresh(tmp, "m3.json")
    outs = []
    rcs = {}
    for label, args in [("show", ("show", "999")), ("status", ("status", "999")),
                        ("check", ("check", "999", "img_open", "--by", "루카")),
                        ("uncheck", ("uncheck", "999", "img_open")),
                        ("report", ("report", "999"))]:
        rc, o, e = run(GATE, db, *args)
        rcs[label] = rc
        outs.append(o + e)
    record("gate", "M3", "없는 임무 ID 전부 거부 (종료 1)", [
        (f"{k} 999 종료 1", v == 1, f"rc={v}") for k, v in rcs.items()
    ] + [
        ("traceback 없음", "Traceback" not in "".join(outs), "traceback 발생"),
        ("오류 메시지 존재", "찾을 수 없습니다" in "".join(outs), "메시지 없음"),
    ])

    # M4: 없는 항목 check/uncheck
    db = fresh(tmp, "m4.json")
    run(GATE, db, "create", "--type", "image", "--title", "검수")
    rc1, o1, e1 = run(GATE, db, "check", "1", "no_such_item", "--by", "루카")
    rc2, o2, e2 = run(GATE, db, "uncheck", "1", "no_such_item")
    data = load_json(db)
    record("gate", "M4", "없는 항목 check/uncheck 거부 (유효 항목 안내, 상태 불변)", [
        ("check 없는 항목 종료 1", rc1 == 1, f"rc={rc1}"),
        ("유효 항목 안내", "img_open" in (o1 + e1), f"err={e1!r}"),
        ("uncheck 없는 항목 종료 1", rc2 == 1, f"rc={rc2}"),
        ("전 항목 미통과 유지", all(not i["passed"] for i in data["missions"][0]["checklist"]),
         f"checklist={data['missions'][0]['checklist']}"),
    ])

    # M5: uncheck 후 복귀
    db = fresh(tmp, "m5.json")
    run(GATE, db, "create", "--type", "music", "--title", "곡 검수")
    run(GATE, db, "check", "1", "--all", "--by", "루카", "--note", "확인")
    rc0, _, _ = run(GATE, db, "status", "1")
    rc1, o1, _ = run(GATE, db, "uncheck", "1", "music_luca")
    rc2, o2, _ = run(GATE, db, "status", "1")
    item = [i for i in load_json(db)["missions"][0]["checklist"] if i["item_id"] == "music_luca"][0]
    rc3, _, _ = run(GATE, db, "check", "1", "music_luca", "--by", "루카")
    rc4, _, _ = run(GATE, db, "status", "1")
    record("gate", "M5", "uncheck 후 보고 불가 복귀·기록 초기화, 재check로 복원", [
        ("전부 통과 상태", rc0 == 0, f"rc={rc0}"),
        ("uncheck 종료 1(게이트 닫힘)", rc1 == 1 and "보고 불가" in o1, f"rc={rc1} out={o1!r}"),
        ("status 보고 불가 복귀", rc2 == 1 and "보고 불가" in o2, f"rc={rc2}"),
        ("검수 기록 초기화", item["passed"] is False and item["checked_by"] == ""
         and item["checked_at"] == "" and item["note"] == "", f"item={item}"),
        ("재check로 보고 가능 복원", rc3 == 0 and rc4 == 0, f"rc3={rc3} rc4={rc4}"),
    ])

    # M6: 유형별 항목 수
    db = fresh(tmp, "m6.json")
    checks = []
    for t, n in EXPECTED_COUNTS.items():
        rc, o, e = run(GATE, db, "create", "--type", t, "--title", f"{t} 임무")
        m = [x for x in load_json(db)["missions"] if x["type"] == t][0]
        ids = [i["item_id"] for i in m["checklist"]]
        checks.append((f"{t} 필수 {n}항목", rc == 0 and len(ids) == n and len(set(ids)) == n,
                       f"rc={rc} ids={ids}"))
    rc, o, e = run(GATE, db, "templates")
    checks.append(("templates 출력 일치", rc == 0 and all(
        f"[{t}]" in o and f"필수 {n}항목" in o for t, n in EXPECTED_COUNTS.items()),
        f"rc={rc} out={o[:200]!r}"))
    record("gate", "M6", "유형별 필수 항목 수 정확 (image6·code6·records5·info5·music4·ops5)", checks)

    # M7: 잘못된 유형/빈 제목 create 거부
    db = fresh(tmp, "m7.json")
    rc1, _, _ = run(GATE, db, "create", "--type", "weird", "--title", "x")
    rc2, o2, e2 = run(GATE, db, "create", "--type", "ops", "--title", "")
    rc3, o3, e3 = run(GATE, db, "create", "--type", "ops", "--title", "   ")
    rc4, _, e4 = run(GATE, db, "create", "--type", "ops", "--title", "정상 임무")
    n = len(load_json(db)["missions"]) if db.exists() else 0
    record("gate", "M7", "잘못된 유형·빈 제목 create 거부 (정상 생성 허용)", [
        ("--type weird 거부(2)", rc1 == 2, f"rc={rc1}"),
        ("--title '' 거부", rc2 == 1, f"rc={rc2} out={o2!r}"),
        ("--title '   ' 거부", rc3 == 1, f"rc={rc3} out={o3!r}"),
        ("정상 create 허용(오탐 없음)", rc4 == 0, f"rc={rc4} err={e4!r}"),
        ("임무 1건만 생성", n == 1, f"n={n}"),
    ])

    # M8: check 규칙 (검수자 필수·기록·모호한 입력 거부)
    db = fresh(tmp, "m8.json")
    run(GATE, db, "create", "--type", "records", "--title", "기록 검수")
    rc1, o1, e1 = run(GATE, db, "check", "1", "rec_source")
    item1 = [i for i in load_json(db)["missions"][0]["checklist"] if i["item_id"] == "rec_source"][0]
    rc2, _, _ = run(GATE, db, "check", "1", "rec_source", "--by", "해온", "--note", "대조 완료")
    item2 = [i for i in load_json(db)["missions"][0]["checklist"] if i["item_id"] == "rec_source"][0]
    rc3, _, _ = run(GATE, db, "check", "1", "rec_source", "--by", "루카")
    item3 = [i for i in load_json(db)["missions"][0]["checklist"] if i["item_id"] == "rec_source"][0]
    rc4, _, _ = run(GATE, db, "check", "1")
    rc5, _, _ = run(GATE, db, "check", "1", "rec_proof", "--all", "--by", "루카")
    rc6, _, _ = run(GATE, db, "check", "1", "--all", "--by", "루카")
    record("gate", "M8", "check 규칙: 검수자 필수·검수자/시각/메모 기록·모호한 입력 거부", [
        ("검수자 없는 check 거부", rc1 == 1 and item1["passed"] is False, f"rc={rc1} item={item1}"),
        ("검수자 있는 check 기록", rc2 == 1 and item2["passed"] is True
         and item2["checked_by"] == "해온" and bool(item2["checked_at"]) and item2["note"] == "대조 완료",
         f"rc={rc2} item={item2}"),
        ("재check 멱등(통과 유지)", item3["passed"] is True, f"item={item3}"),
        ("항목·--all 둘 다 없음 거부", rc4 == 1, f"rc={rc4}"),
        ("항목과 --all 동시 지정 거부", rc5 == 1, f"rc={rc5}"),
        ("--all 일괄 통과", rc6 == 0, f"rc={rc6}"),
    ])

    # M9: 깨진/구조 손상 JSON·게이트 우회 시도
    def base_mission(checklist):
        return {"id": 1, "type": "image", "title": "검수", "owner": "", "description": "",
                "checklist": checklist, "created_at": "2026-12-16T10:00:00+09:00",
                "updated_at": "2026-12-16T10:00:00+09:00"}

    def ci(item_id, passed=False, by="", at=""):
        return {"item_id": item_id, "name": item_id, "criteria": "기준", "passed": passed,
                "checked_by": by, "checked_at": at, "note": ""}

    img_ids = ["img_open", "img_identity", "img_cutout", "img_quality", "img_naming", "img_luca"]
    full_pass = [ci(i, True, "루카", "2026-12-16T10:00:00+09:00") for i in img_ids]
    variants = {
        "문법 깨진 JSON": None,  # raw text below
        "missions 누락": {"next_id": 1},
        "빈 체크리스트(게이트 우회)": {"next_id": 2, "missions": [base_mission([])]},
        "필수 항목 삭제(게이트 우회)": {"next_id": 2, "missions": [base_mission(full_pass[:-1])]},
        "검수자 없는 통과 위조": {"next_id": 2, "missions": [base_mission(
            [ci(i, True, "", "") for i in img_ids])]},
        "passed 비불리언": {"next_id": 2, "missions": [base_mission(
            [ci(i, "yes", "루카", "2026-12-16T10:00:00+09:00") for i in img_ids])]},
        "알 수 없는 유형": {"next_id": 2, "missions": [
            {**base_mission(full_pass), "type": "weird"}]},
        "중복 임무 ID": {"next_id": 3, "missions": [base_mission(full_pass), base_mission(full_pass)]},
        "next_id 불일치": {"next_id": 1, "missions": [base_mission(full_pass)]},
    }
    checks = []
    for label, payload in variants.items():
        db = fresh(tmp, "m9.json")
        if payload is None:
            db.write_text("{깨진,,,", encoding="utf-8")
        else:
            db.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        rc, o, e = run(GATE, db, "status", "1")
        checks.append((f"{label} → 보고 불가/거부", rc == 1 and "Traceback" not in (o + e)
                       and "보고 가능" not in o, f"rc={rc} out={o[:120]!r} err={e[:200]!r}"))
    # 정상 구조(전부 통과·검수자 있음)는 허용 (오탐 없음)
    db = fresh(tmp, "m9-ok.json")
    db.write_text(json.dumps({"next_id": 2, "missions": [base_mission(full_pass)]}, ensure_ascii=False),
                  encoding="utf-8")
    rc, o, e = run(GATE, db, "status", "1")
    checks.append(("정상 통과 데이터 허용(오탐 없음)", rc == 0 and "보고 가능" in o, f"rc={rc} err={e!r}"))
    record("gate", "M9", "깨진/구조 손상 JSON·게이트 우회(항목 삭제·통과 위조) 차단", checks)

    # M10: 리포트·목록 정확성
    db = fresh(tmp, "m10.json")
    run(GATE, db, "create", "--type", "info", "--title", "탐색 보고")
    run(GATE, db, "check", "1", "info_cross", "--by", "테오")
    run(GATE, db, "check", "1", "info_fresh", "--by", "테오")
    out = tmp / "gate-report-test.md"
    rc1, o1, e1 = run(GATE, db, "report", "1", "--out", str(out))
    md = out.read_text(encoding="utf-8") if out.exists() else ""
    rc2, o2, _ = run(GATE, db, "list")
    run(GATE, db, "check", "1", "--all", "--by", "루카")
    rc3, o3, _ = run(GATE, db, "report", "1", "--out", str(out))
    md2 = out.read_text(encoding="utf-8")
    rc4, o4, _ = run(GATE, db, "list")
    record("gate", "M10", "리포트·목록 정확성 (미통과 항목/기준 나열, 통과 판정)", [
        ("미통과 리포트 종료 1", rc1 == 1, f"rc={rc1} err={e1!r}"),
        ("리포트에 보고 불가 판정", "보고 불가" in md, md[:200]),
        ("남은 항목 나열", all(x in md for x in ["info_precision", "info_report", "info_luca"]), md[-400:]),
        ("검수 기준 포함", "정밀 검사" in md, "기준 없음"),
        ("list 보고 불가 (2/5)", rc2 == 0 and "보고 불가" in o2 and "2/5" in o2, f"out={o2!r}"),
        ("통과 리포트 종료 0", rc3 == 0, f"rc={rc3}"),
        ("통과 판정 문구", "전 항목 통과" in md2 and "보고 가능" in md2, md2[:300]),
        ("list 보고 가능 (5/5)", rc4 == 0 and "보고 가능" in o4 and "5/5" in o4, f"out={o4!r}"),
    ])


def main():
    global VERBOSE
    ap = argparse.ArgumentParser(description="운영·지원부 강화 검수 복합 테스트")
    ap.add_argument("--verbose", action="store_true", help="통과한 하위검사도 출력")
    args = ap.parse_args()
    VERBOSE = args.verbose

    before_a = snapshot(REAL_AGENDA)
    before_m = snapshot(REAL_MISSIONS)

    with tempfile.TemporaryDirectory(prefix="ops-composite-") as td:
        tmp = Path(td)
        test_agenda(tmp)
        test_gate(tmp)

    after_a = snapshot(REAL_AGENDA)
    after_m = snapshot(REAL_MISSIONS)
    guard_ok = (before_a == after_a) and (before_m == after_m)
    print(f"\n[GUARD] {'PASS' if guard_ok else 'FAIL'} 실데이터 무오염 "
          f"(agenda.json {'불변' if before_a == after_a else '변경됨'}, "
          f"missions.json {'불변' if before_m == after_m else '변경됨'})")

    agenda = [r for r in RESULTS if r[0] == "agenda"]
    gate = [r for r in RESULTS if r[0] == "gate"]
    a_pass = sum(1 for r in agenda if r[3])
    g_pass = sum(1 for r in gate if r[3])
    total_sub = sum(len(r[5]) for r in RESULTS)
    failed_sub = sum(len(r[4]) for r in RESULTS)
    print(f"\n=== 종합 ===")
    print(f"agenda_tracker: {a_pass}/10 변수 통과")
    print(f"mission_gate:   {g_pass}/10 변수 통과")
    print(f"하위검사: {total_sub - failed_sub}/{total_sub} 통과")
    all_pass = a_pass == 10 and g_pass == 10 and guard_ok
    print(f"최종 판정: {'PASS — 강화 검수 통과' if all_pass else 'FAIL — 강화 필요'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
