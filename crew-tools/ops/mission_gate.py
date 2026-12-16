#!/usr/bin/env python3
"""
mission_gate.py — 루루 크루 운영·지원부 임무 검수 게이트

임무 유형(image/code/records/info/music/ops)별 필수 검수 체크리스트를 생성하고,
항목별 통과를 기록한다. 전부 통과해야만 "보고 가능" 상태가 된다.
상태는 JSON으로 저장하며, status/report 명령은 게이트 결과에 따라 종료 코드를 반환한다.

사용 예:
  python3 mission_gate.py templates
  python3 mission_gate.py create --type image --title "전 인원 단체샷" --owner 비비
  python3 mission_gate.py list
  python3 mission_gate.py show 1
  python3 mission_gate.py check 1 img_open --by 루카 --note "전장 직접 확인"
  python3 mission_gate.py check 1 --all --by 루카
  python3 mission_gate.py uncheck 1 img_open
  python3 mission_gate.py status 1
  python3 mission_gate.py report 1

종료 코드:
  0 = 성공 / 게이트 통과(보고 가능)
  1 = 실패 / 게이트 미통과(보고 불가), 임무·항목 없음 등
  2 = 사용법 오류 (argparse 기본값)
"""
import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "data" / "missions.json"
DEFAULT_REPORT_DIR = BASE_DIR / "reports"

# 유형별 필수 검수 체크리스트: (항목 id, 항목명, 검수 기준)
CHECKLISTS = {
    "image": [
        ("img_open", "전장 직접 열어 검수", "결과 이미지를 전장 열어 직접 확인했다 (보고 전 필수, AGENTS.md 교훈)"),
        ("img_identity", "인원·캐릭터 동일성 확인", "인원 수와 캐릭터 동일성이 명단·모델 시트와 일치한다"),
        ("img_cutout", "컷아웃·합성 경계 확인", "컷아웃 컨택트 시트로 전원을 확인했고 합성 경계·잘림이 없다"),
        ("img_quality", "해상도·파일 형식 확인", "해상도와 파일 형식(webp 등)이 용도에 맞고 파일이 정상 열람된다"),
        ("img_naming", "파일 경로·명명 규칙 확인", "파일이 정해진 경로에 규칙대로 저장됐다"),
        ("img_luca", "루카 최종 검수", "부대장 루카의 최종 검수를 통과했다"),
    ],
    "code": [
        ("code_review", "설계 검토 완료", "설계 검토 담당의 검토를 거쳤다"),
        ("code_run", "실제 실행 테스트", "프로그램을 실제로 실행해 동작을 확인했다"),
        ("code_output", "출력 결과 검증", "테스트 입력에 대한 출력이 기대와 일치한다"),
        ("code_error", "에러 처리·종료 코드 확인", "실패 경로와 종료 코드(0/1) 의미가 명확하다"),
        ("code_readme", "README 사용법 작성", "실행 명령 예시와 입력/출력 형식이 문서화됐다"),
        ("code_luca", "루카 최종 검수", "부대장 루카의 최종 검수를 통과했다"),
    ],
    "records": [
        ("rec_source", "원자료 대조", "기록 내용이 원자료(회의·결과물)와 일치한다"),
        ("rec_accuracy", "이름·날짜 정확성 확인", "이름, 날짜, 식별자가 원본과 문자 단위로 일치한다"),
        ("rec_notion", "Notion 기록 완료", "회의 기록은 Notion에 작성됐다 (운영 규칙 7)"),
        ("rec_proof", "오탈자·양식 검수", "오탈자와 보고 양식을 검수했다"),
        ("rec_luca", "루카 최종 검수", "부대장 루카의 최종 검수를 통과했다"),
    ],
    "info": [
        ("info_cross", "출처 교차 확인", "핵심 사실을 2개 이상 출처로 교차 확인했다"),
        ("info_fresh", "최신성 확인", "정보의 날짜·최신성을 확인하고 출처를 밝혔다"),
        ("info_precision", "정밀 검사 완료", "정밀 검사 담당(가온)의 검사를 거쳤다"),
        ("info_report", "보고서 양식 작성", "완료·진행·문제 양식으로 보고서를 정리했다"),
        ("info_luca", "루카 검열", "부대장 루카의 검열을 통과했다"),
    ],
    "music": [
        ("music_prompt", "가사·프롬프트 기록", "사용한 가사와 생성 프롬프트를 기록했다"),
        ("music_play", "파일 재생 확인", "음원 파일이 정상 재생되고 길이가 적정하다"),
        ("music_meta", "메타데이터 확인", "곡명·파일 경로·명명 규칙이 맞다"),
        ("music_luca", "루카 최종 검수", "부대장 루카의 최종 검수를 통과했다"),
    ],
    "ops": [
        ("ops_agenda", "안건·일정 확인", "관련 안건과 일정을 agenda_tracker로 확인했다"),
        ("ops_assign", "담당자 배정", "정 역할 담당을 먼저 배정했고 필요 시 멀티 지원을 정했다"),
        ("ops_briefing", "브리핑 생성", "일일 브리핑에 반영했다"),
        ("ops_followup", "후속 조치 등록", "남은 후속 조치를 안건으로 등록했다"),
        ("ops_luca", "루카 최종 검수", "부대장 루카의 최종 검수를 통과했다"),
    ],
}

TYPE_LABEL = {
    "image": "이미지 (디자인·영상부)",
    "code": "코드 (코드 작성부)",
    "records": "기록·문서 (기록·문서부)",
    "info": "정보탐색 (정보탐색부)",
    "music": "음악·콘텐츠 (음악·콘텐츠부)",
    "ops": "운영·지원 (운영·지원부)",
}


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _db_fail(db_path: Path, reason: str):
    print(f"오류: 데이터가 손상됐습니다: {db_path} ({reason})", file=sys.stderr)
    sys.exit(1)


def _validate_db(data, db_path: Path) -> None:
    """JSON 구조·게이트 무결성을 검사한다.

    체크리스트 항목 삭제나 검수자 없는 통과 위조 같은 게이트 우회를 막기 위해,
    각 임무의 체크리스트가 유형별 필수 항목과 정확히 일치하는지, 통과 항목에는
    검수자와 검수 시각이 기록됐는지까지 검증한다. 손상 시 종료 코드 1로 거부한다.
    """
    if not isinstance(data, dict):
        _db_fail(db_path, "최상위 값이 객체가 아님")
    if "missions" not in data or "next_id" not in data:
        _db_fail(db_path, "missions/next_id 필드 누락")
    missions, next_id = data["missions"], data["next_id"]
    if not isinstance(missions, list):
        _db_fail(db_path, "missions가 리스트가 아님")
    if not isinstance(next_id, int) or isinstance(next_id, bool) or next_id < 1:
        _db_fail(db_path, "next_id가 1 이상의 정수가 아님")
    seen_ids = set()
    for idx, m in enumerate(missions):
        if not isinstance(m, dict):
            _db_fail(db_path, f"missions[{idx}]가 객체가 아님")
        for field in ["id", "type", "title", "owner", "description", "checklist",
                      "created_at", "updated_at"]:
            if field not in m:
                _db_fail(db_path, f"missions[{idx}]에 {field} 필드 누락")
        if not isinstance(m["id"], int) or isinstance(m["id"], bool) or m["id"] < 1:
            _db_fail(db_path, f"missions[{idx}]의 id가 1 이상의 정수가 아님")
        if m["id"] in seen_ids:
            _db_fail(db_path, f"임무 ID {m['id']} 중복")
        seen_ids.add(m["id"])
        if m["type"] not in CHECKLISTS:
            _db_fail(db_path, f"임무 {m['id']}의 type 값 오류: {m['type']!r}")
        for field in ["title", "owner", "description", "created_at", "updated_at"]:
            if not isinstance(m[field], str):
                _db_fail(db_path, f"임무 {m['id']}의 {field}가 문자열이 아님")
        if not m["title"].strip():
            _db_fail(db_path, f"임무 {m['id']}의 제목이 비어 있음")
        checklist = m["checklist"]
        if not isinstance(checklist, list) or not checklist:
            _db_fail(db_path, f"임무 {m['id']}의 체크리스트가 비어 있거나 리스트가 아님")
        expected_ids = [item_id for item_id, _, _ in CHECKLISTS[m["type"]]]
        actual_ids = []
        for ci in checklist:
            if not isinstance(ci, dict):
                _db_fail(db_path, f"임무 {m['id']}의 체크리스트 항목이 객체가 아님")
            for field in ["item_id", "name", "criteria", "passed", "checked_by", "checked_at", "note"]:
                if field not in ci:
                    _db_fail(db_path, f"임무 {m['id']} 항목에 {field} 필드 누락")
            if not isinstance(ci["passed"], bool):
                _db_fail(db_path, f"임무 {m['id']} 항목 {ci.get('item_id')!r}의 passed가 불리언이 아님")
            for field in ["item_id", "name", "criteria", "checked_by", "checked_at", "note"]:
                if not isinstance(ci[field], str):
                    _db_fail(db_path, f"임무 {m['id']} 항목의 {field}가 문자열이 아님")
            if ci["passed"] and (not ci["checked_by"].strip() or not ci["checked_at"].strip()):
                _db_fail(db_path, f"임무 {m['id']} 항목 {ci['item_id']}은 통과 상태이나 검수자/검수 시각이 없음")
            actual_ids.append(ci["item_id"])
        if sorted(actual_ids) != sorted(expected_ids):
            _db_fail(db_path, f"임무 {m['id']}의 체크리스트가 유형 {m['type']} 필수 항목과 일치하지 않음 "
                              f"(기대: {expected_ids}, 실제: {actual_ids})")
    if seen_ids and next_id <= max(seen_ids):
        _db_fail(db_path, f"next_id({next_id})가 기존 최대 ID({max(seen_ids)})보다 큼이 아님")


def load_db(db_path: Path) -> dict:
    if not db_path.exists():
        return {"next_id": 1, "missions": []}
    try:
        data = json.loads(db_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"오류: JSON 파일을 읽을 수 없습니다: {db_path} ({e})", file=sys.stderr)
        sys.exit(1)
    except OSError as e:
        print(f"오류: 데이터 파일을 읽을 수 없습니다: {db_path} ({e})", file=sys.stderr)
        sys.exit(1)
    _validate_db(data, db_path)
    return data


def save_db(db_path: Path, data: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_mission(data: dict, mission_id: int):
    for m in data["missions"]:
        if m["id"] == mission_id:
            return m
    return None


def gate_status(mission: dict):
    """(통과 여부, 통과 수, 전체 수, 미통과 항목 목록) 반환"""
    items = mission["checklist"]
    passed = [i for i in items if i["passed"]]
    pending = [i for i in items if not i["passed"]]
    # 빈 체크리스트는 통과로 치지 않는다 (게이트 우회 방지, load 검증과 이중 방어)
    ok = len(items) > 0 and len(pending) == 0
    return (ok, len(passed), len(items), pending)


def cmd_templates(args) -> int:
    for t, items in CHECKLISTS.items():
        print(f"[{t}] {TYPE_LABEL[t]} — 필수 {len(items)}항목")
        for item_id, name, criteria in items:
            print(f"  - {item_id}: {name} — {criteria}")
    return 0


def cmd_create(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    title = (args.title or "").strip()
    if not title:
        print("오류: 임무 제목이 비어 있습니다.", file=sys.stderr)
        return 1
    args.title = title
    checklist = [
        {"item_id": item_id, "name": name, "criteria": criteria,
         "passed": False, "checked_by": "", "checked_at": "", "note": ""}
        for item_id, name, criteria in CHECKLISTS[args.type]
    ]
    mission = {
        "id": data["next_id"],
        "type": args.type,
        "title": args.title,
        "owner": args.owner or "",
        "description": args.description or "",
        "checklist": checklist,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    data["next_id"] += 1
    data["missions"].append(mission)
    save_db(db_path, data)
    print(f"임무 생성 완료: [{mission['id']}] [{args.type}] {mission['title']} "
          f"(필수 검수 {len(checklist)}항목, 상태: 보고 불가)")
    for i in checklist:
        print(f"  [ ] {i['item_id']}: {i['name']}")
    return 0


def cmd_list(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    if not data["missions"]:
        print("등록된 임무가 없습니다.")
        return 0
    print(f"임무 {len(data['missions'])}건")
    for m in data["missions"]:
        ok, p, total, _ = gate_status(m)
        state = "보고 가능" if ok else "보고 불가"
        print(f"[{m['id']}] [{m['type']}] {m['title']} — {state} ({p}/{total} 통과)"
              + (f" | 담당: {m['owner']}" if m.get("owner") else ""))
    return 0


def print_mission(m: dict) -> None:
    ok, p, total, pending = gate_status(m)
    state = "보고 가능" if ok else "보고 불가"
    print(f"임무 [{m['id']}] [{TYPE_LABEL[m['type']]}] {m['title']}")
    if m.get("owner"):
        print(f"담당: {m['owner']}")
    if m.get("description"):
        print(f"설명: {m['description']}")
    print(f"생성: {m['created_at']} | 최종 수정: {m['updated_at']}")
    print(f"게이트 상태: {state} ({p}/{total} 통과)")
    print("체크리스트:")
    for i in m["checklist"]:
        mark = "[x]" if i["passed"] else "[ ]"
        extra = ""
        if i["passed"]:
            extra = f" — {i['checked_by']} ({i['checked_at']})"
            if i.get("note"):
                extra += f" | 메모: {i['note']}"
        print(f"  {mark} {i['item_id']}: {i['name']}{extra}")
        print(f"      기준: {i['criteria']}")
    if pending:
        print(f"미통과 항목: {', '.join(i['item_id'] for i in pending)}")


def cmd_show(args) -> int:
    data = load_db(Path(args.db))
    m = find_mission(data, args.id)
    if m is None:
        print(f"오류: ID {args.id}인 임무를 찾을 수 없습니다.", file=sys.stderr)
        return 1
    print_mission(m)
    ok, _, _, _ = gate_status(m)
    return 0 if ok else 1


def cmd_check(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    m = find_mission(data, args.id)
    if m is None:
        print(f"오류: ID {args.id}인 임무를 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if args.all and args.item:
        print("오류: 항목 id와 --all을 동시에 지정할 수 없습니다.", file=sys.stderr)
        return 1
    if not (args.by or "").strip():
        print("오류: 검수자(--by)를 지정하세요. 검수자 없는 통과 기록은 허용하지 않습니다.", file=sys.stderr)
        return 1
    args.by = args.by.strip()
    if args.all:
        targets = list(m["checklist"])
    else:
        if not args.item:
            print("오류: 통과시킬 항목 id를 지정하거나 --all을 쓰세요.", file=sys.stderr)
            return 1
        targets = [i for i in m["checklist"] if i["item_id"] == args.item]
        if not targets:
            valid = ", ".join(i["item_id"] for i in m["checklist"])
            print(f"오류: 항목 '{args.item}'을 찾을 수 없습니다. 유효한 항목: {valid}", file=sys.stderr)
            return 1
    for i in targets:
        i["passed"] = True
        i["checked_by"] = args.by or ""
        i["checked_at"] = now_iso()
        if args.note:
            i["note"] = args.note
    m["updated_at"] = now_iso()
    save_db(db_path, data)
    ok, p, total, pending = gate_status(m)
    names = ", ".join(i["item_id"] for i in targets)
    print(f"통과 기록 완료: 임무 [{m['id']}] 항목 {names} (검수자: {args.by or '미기재'})")
    print(f"게이트 상태: {'보고 가능' if ok else '보고 불가'} ({p}/{total} 통과)"
          + (f" | 미통과: {', '.join(i['item_id'] for i in pending)}" if pending else ""))
    return 0 if ok else 1


def cmd_uncheck(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    m = find_mission(data, args.id)
    if m is None:
        print(f"오류: ID {args.id}인 임무를 찾을 수 없습니다.", file=sys.stderr)
        return 1
    targets = [i for i in m["checklist"] if i["item_id"] == args.item]
    if not targets:
        valid = ", ".join(i["item_id"] for i in m["checklist"])
        print(f"오류: 항목 '{args.item}'을 찾을 수 없습니다. 유효한 항목: {valid}", file=sys.stderr)
        return 1
    for i in targets:
        i["passed"] = False
        i["checked_by"] = ""
        i["checked_at"] = ""
        i["note"] = ""
    m["updated_at"] = now_iso()
    save_db(db_path, data)
    ok, p, total, _ = gate_status(m)
    print(f"통과 취소 완료: 임무 [{m['id']}] 항목 {args.item}")
    print(f"게이트 상태: {'보고 가능' if ok else '보고 불가'} ({p}/{total} 통과)")
    return 0 if ok else 1


def build_report(m: dict) -> str:
    ok, p, total, pending = gate_status(m)
    state = "보고 가능" if ok else "보고 불가"
    lines = []
    lines.append(f"# 임무 검수 게이트 리포트 — [{m['id']}] {m['title']}")
    lines.append("")
    lines.append(f"> 운영·지원부 검수 게이트 (부서장 소라) | 생성 시각: {now_iso()}")
    lines.append("")
    lines.append(f"- 임무 유형: {TYPE_LABEL[m['type']]} (`{m['type']}`)")
    if m.get("owner"):
        lines.append(f"- 담당: {m['owner']}")
    if m.get("description"):
        lines.append(f"- 설명: {m['description']}")
    lines.append(f"- 생성: {m['created_at']} | 최종 수정: {m['updated_at']}")
    lines.append(f"- **게이트 판정: {state}** ({p}/{total} 항목 통과)")
    lines.append("")
    lines.append("## 체크리스트")
    lines.append("")
    lines.append("| 항목 | 검수 기준 | 결과 | 검수자 | 검수 시각 | 메모 |")
    lines.append("|---|---|---|---|---|---|")
    for i in m["checklist"]:
        result = "통과" if i["passed"] else "미통과"
        lines.append(f"| {i['name']} (`{i['item_id']}`) | {i['criteria']} | {result} | "
                     f"{i['checked_by'] or '-'} | {i['checked_at'] or '-'} | {i['note'] or '-'} |")
    lines.append("")
    if ok:
        lines.append("## 판정")
        lines.append("")
        lines.append("전 항목 통과. 루안에게 최종 보고할 수 있다. (운영 규칙 5·6)")
    else:
        lines.append("## 판정")
        lines.append("")
        lines.append("미통과 항목이 있어 아직 보고할 수 없다. 아래 항목을 검수한 뒤 다시 판정하라.")
        lines.append("")
        for i in pending:
            lines.append(f"- `{i['item_id']}` {i['name']} — {i['criteria']}")
    lines.append("")
    return "\n".join(lines)


def cmd_status(args) -> int:
    data = load_db(Path(args.db))
    m = find_mission(data, args.id)
    if m is None:
        print(f"오류: ID {args.id}인 임무를 찾을 수 없습니다.", file=sys.stderr)
        return 1
    ok, p, total, pending = gate_status(m)
    print(f"임무 [{m['id']}] {m['title']}: {'보고 가능' if ok else '보고 불가'} ({p}/{total} 통과)")
    if pending:
        print(f"미통과 항목: {', '.join(i['item_id'] for i in pending)}")
    return 0 if ok else 1


def cmd_report(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    m = find_mission(data, args.id)
    if m is None:
        print(f"오류: ID {args.id}인 임무를 찾을 수 없습니다.", file=sys.stderr)
        return 1
    md = build_report(m)
    if args.stdout:
        print(md)
    else:
        out_path = Path(args.out) if args.out else (DEFAULT_REPORT_DIR / f"gate-report-{m['id']}.md")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")
        print(f"리포트 생성 완료: {out_path}")
    ok, p, total, pending = gate_status(m)
    print(f"게이트 판정: {'보고 가능' if ok else '보고 불가'} ({p}/{total} 통과)"
          + (f" | 미통과: {', '.join(i['item_id'] for i in pending)}" if pending else ""))
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mission_gate.py", description="루루 크루 임무 검수 게이트")
    p.add_argument("--db", default=str(DEFAULT_DB), help=f"JSON 데이터 파일 경로 (기본값: {DEFAULT_DB})")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("templates", help="유형별 체크리스트 템플릿 조회")
    s.set_defaults(func=cmd_templates)

    s = sub.add_parser("create", help="새 임무 생성 (체크리스트 자동 생성)")
    s.add_argument("--type", choices=sorted(CHECKLISTS.keys()), required=True, help="임무 유형")
    s.add_argument("--title", required=True, help="임무 제목")
    s.add_argument("--owner", default="", help="담당자")
    s.add_argument("--description", default="", help="설명")
    s.set_defaults(func=cmd_create)

    s = sub.add_parser("list", help="임무 목록과 게이트 상태 조회")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("show", help="임무 상세 조회 (게이트 통과 시 종료 코드 0, 미통과 시 1)")
    s.add_argument("id", type=int, help="임무 ID")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("check", help="체크리스트 항목 통과 기록")
    s.add_argument("id", type=int, help="임무 ID")
    s.add_argument("item", nargs="?", default=None, help="항목 id (예: img_open)")
    s.add_argument("--all", action="store_true", help="전 항목 통과 처리")
    s.add_argument("--by", default="", help="검수자 이름")
    s.add_argument("--note", default="", help="검수 메모")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("uncheck", help="항목 통과 취소")
    s.add_argument("id", type=int, help="임무 ID")
    s.add_argument("item", help="항목 id")
    s.set_defaults(func=cmd_uncheck)

    s = sub.add_parser("status", help="게이트 판정만 조회 (통과 0, 미통과 1)")
    s.add_argument("id", type=int, help="임무 ID")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("report", help="검수 리포트 마크다운 생성 (통과 0, 미통과 1)")
    s.add_argument("id", type=int, help="임무 ID")
    s.add_argument("--out", default=None, help="출력 파일 경로")
    s.add_argument("--stdout", action="store_true", help="파일 대신 화면에 출력")
    s.set_defaults(func=cmd_report)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
