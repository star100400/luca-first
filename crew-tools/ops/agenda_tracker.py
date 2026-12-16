#!/usr/bin/env python3
"""
agenda_tracker.py — 루루 크루 운영·지원부 안건 관리 도구

남은 안건을 JSON으로 관리하고(add/list/update/done), 매일 브리핑 마크다운을 생성한다.
부서장: 소라 (운영·지원부)

사용 예:
  python3 agenda_tracker.py init
  python3 agenda_tracker.py add "Shop Pay 연결 마무리" --priority high --owner 루안
  python3 agenda_tracker.py list
  python3 agenda_tracker.py update 1 --status in_progress --note "승인 대기 중"
  python3 agenda_tracker.py done 1
  python3 agenda_tracker.py briefing
  python3 agenda_tracker.py briefing --out reports/briefing-2026-12-16.md

종료 코드:
  0 = 성공
  1 = 실패 (안건 없음, 파일 오류 등)
  2 = 사용법 오류 (argparse 기본값)
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "data" / "agenda.json"
DEFAULT_REPORT_DIR = BASE_DIR / "reports"

VALID_STATUS = ["pending", "in_progress", "blocked", "done"]
VALID_PRIORITY = ["high", "normal", "low"]
STATUS_LABEL = {"pending": "대기", "in_progress": "진행 중", "blocked": "막힘", "done": "완료"}
PRIORITY_LABEL = {"high": "높음", "normal": "보통", "low": "낮음"}
PRIORITY_ORDER = {"high": 0, "normal": 1, "low": 2}

SEED_ITEMS = [
    {
        "title": "Shop Pay 연결 마무리",
        "description": "전용 결제 지갑 Shop Pay 연결 승인을 기다리는 중. 충전 금액과 1회 한도는 루안이 직접 정한다.",
        "priority": "high",
        "owner": "루안",
        "status": "pending",
        "tags": ["결제", "연결"],
    },
    {
        "title": "여행 커넥터(Expedia·MyRealTrip·Klook) 재시도",
        "description": "이용 가능 여부 확인이 일시적으로 실패해 연기된 여행 커넥터 3종의 연결을 다시 시도한다.",
        "priority": "normal",
        "owner": "루카",
        "status": "pending",
        "tags": ["여행", "커넥터"],
    },
    {
        "title": "매일 Gmail 요약 설정 여부 결정",
        "description": "계정·보안 알림과 Suno 곡 활동 업데이트 중심의 매일 Gmail 요약 설정 제안에 대한 루안의 선택을 받는다.",
        "priority": "normal",
        "owner": "루안",
        "status": "pending",
        "tags": ["Gmail", "자동화"],
    },
]


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def is_valid_date(s: str) -> bool:
    """YYYY-MM-DD 형식이고 실제로 존재하는 날짜인지 검사한다."""
    if not isinstance(s, str) or not DATE_RE.match(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
    except ValueError:
        return False
    return True


def _db_fail(db_path: Path, reason: str):
    print(f"오류: 데이터가 손상됐습니다: {db_path} ({reason})", file=sys.stderr)
    sys.exit(1)


def _validate_db(data, db_path: Path) -> None:
    """JSON 구조·값 무결성을 검사한다. 손상 시 traceback 없이 종료 코드 1로 거부한다."""
    if not isinstance(data, dict):
        _db_fail(db_path, "최상위 값이 객체가 아님")
    if "items" not in data or "next_id" not in data:
        _db_fail(db_path, "items/next_id 필드 누락")
    items, next_id = data["items"], data["next_id"]
    if not isinstance(items, list):
        _db_fail(db_path, "items가 리스트가 아님")
    if not isinstance(next_id, int) or isinstance(next_id, bool) or next_id < 1:
        _db_fail(db_path, "next_id가 1 이상의 정수가 아님")
    required_str = ["title", "description", "owner", "due", "created_at", "updated_at", "done_at"]
    seen_ids = set()
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            _db_fail(db_path, f"items[{idx}]가 객체가 아님")
        for field in ["id", "status", "priority", "tags", "notes", *required_str]:
            if field not in it:
                _db_fail(db_path, f"items[{idx}]에 {field} 필드 누락")
        if not isinstance(it["id"], int) or isinstance(it["id"], bool) or it["id"] < 1:
            _db_fail(db_path, f"items[{idx}]의 id가 1 이상의 정수가 아님")
        if it["id"] in seen_ids:
            _db_fail(db_path, f"안건 ID {it['id']} 중복")
        seen_ids.add(it["id"])
        for field in required_str:
            if not isinstance(it[field], str):
                _db_fail(db_path, f"안건 {it['id']}의 {field}가 문자열이 아님")
        if not it["title"].strip():
            _db_fail(db_path, f"안건 {it['id']}의 제목이 비어 있음")
        if it["status"] not in VALID_STATUS:
            _db_fail(db_path, f"안건 {it['id']}의 status 값 오류: {it['status']!r}")
        if it["priority"] not in VALID_PRIORITY:
            _db_fail(db_path, f"안건 {it['id']}의 priority 값 오류: {it['priority']!r}")
        if it["due"] and not is_valid_date(it["due"]):
            _db_fail(db_path, f"안건 {it['id']}의 due 값 오류: {it['due']!r}")
        if not isinstance(it["tags"], list) or not all(isinstance(t, str) for t in it["tags"]):
            _db_fail(db_path, f"안건 {it['id']}의 tags가 문자열 리스트가 아님")
        if not isinstance(it["notes"], list) or not all(
                isinstance(n, dict) and isinstance(n.get("at"), str) and isinstance(n.get("text"), str)
                for n in it["notes"]):
            _db_fail(db_path, f"안건 {it['id']}의 notes 형식이 올바르지 않음")
    if seen_ids and next_id <= max(seen_ids):
        _db_fail(db_path, f"next_id({next_id})가 기존 최대 ID({max(seen_ids)})보다 큼이 아님")


def load_db(db_path: Path) -> dict:
    if not db_path.exists():
        return {"next_id": 1, "items": []}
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


def find_open_duplicate(data: dict, title: str, exclude_id=None):
    """미완료 안건 중 동일 제목(공백 제거 기준)이 있으면 그 안건을 반환한다."""
    for it in data["items"]:
        if it["id"] == exclude_id:
            continue
        if it["status"] != "done" and it["title"].strip() == title:
            return it
    return None


def save_db(db_path: Path, data: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_item(data: dict, item_id: int):
    for it in data["items"]:
        if it["id"] == item_id:
            return it
    return None


def make_item(data: dict, title: str, description: str = "", priority: str = "normal",
              owner: str = "", due: str = "", tags=None) -> dict:
    item = {
        "id": data["next_id"],
        "title": title,
        "description": description or "",
        "status": "pending",
        "priority": priority,
        "owner": owner or "",
        "due": due or "",
        "tags": tags or [],
        "notes": [],
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "done_at": "",
    }
    data["next_id"] += 1
    data["items"].append(item)
    return item


def format_item_line(it: dict) -> str:
    due = f" | 기한: {it['due']}" if it.get("due") else ""
    owner = f" | 담당: {it['owner']}" if it.get("owner") else ""
    tags = f" | 태그: {', '.join(it['tags'])}" if it.get("tags") else ""
    return (f"[{it['id']}] [{STATUS_LABEL[it['status']]}] [{PRIORITY_LABEL[it['priority']]}] "
            f"{it['title']}{owner}{due}{tags}")


def cmd_init(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    if data["items"] and not args.force:
        print(f"이미 안건이 {len(data['items'])}건 등록되어 있습니다. 다시 초기화하려면 --force를 쓰세요.")
        return 1
    if args.force:
        data = {"next_id": 1, "items": []}
    added = []
    for seed in SEED_ITEMS:
        it = make_item(data, seed["title"], seed["description"], seed["priority"],
                       seed["owner"], "", seed["tags"])
        added.append(it)
    save_db(db_path, data)
    print(f"초기 데이터 {len(added)}건 등록 완료: {db_path}")
    for it in added:
        print(format_item_line(it))
    return 0


def cmd_add(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    title = (args.title or "").strip()
    if not title:
        print("오류: 안건 제목이 비어 있습니다.", file=sys.stderr)
        return 1
    due = (args.due or "").strip()
    if due and not is_valid_date(due):
        print(f"오류: 기한 형식이 올바르지 않습니다: {args.due!r} (YYYY-MM-DD 실존 날짜)", file=sys.stderr)
        return 1
    dup = find_open_duplicate(data, title)
    if dup is not None:
        print(f"오류: 미완료 안건 [{dup['id']}]과 제목이 중복됩니다: {title}", file=sys.stderr)
        return 1
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
    it = make_item(data, title, args.description or "", args.priority,
                   args.owner or "", due, tags)
    save_db(db_path, data)
    print(f"안건 등록 완료: {format_item_line(it)}")
    return 0


def cmd_list(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    items = list(data["items"])
    if args.status:
        items = [i for i in items if i["status"] == args.status]
    elif not args.all:
        items = [i for i in items if i["status"] != "done"]
    items.sort(key=lambda i: (PRIORITY_ORDER[i["priority"]], i["id"]))
    if not items:
        print("표시할 안건이 없습니다.")
        return 0
    print(f"안건 {len(items)}건 (전체 {len(data['items'])}건 중)")
    for it in items:
        print(format_item_line(it))
        if it.get("description"):
            print(f"    설명: {it['description']}")
        if it.get("notes"):
            print(f"    최근 메모: {it['notes'][-1]['text']} ({it['notes'][-1]['at']})")
    return 0


def cmd_update(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    it = find_item(data, args.id)
    if it is None:
        print(f"오류: ID {args.id}인 안건을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    # 입력 검증 (검증 실패 시 데이터를 바꾸지 않는다)
    new_title = None
    if args.title is not None:
        new_title = args.title.strip()
        if not new_title:
            print("오류: 안건 제목이 비어 있습니다.", file=sys.stderr)
            return 1
        effective_status = args.status or it["status"]
        if effective_status != "done":
            dup = find_open_duplicate(data, new_title, exclude_id=it["id"])
            if dup is not None:
                print(f"오류: 미완료 안건 [{dup['id']}]과 제목이 중복됩니다: {new_title}", file=sys.stderr)
                return 1
    new_due = None
    if args.due is not None:
        new_due = args.due.strip()
        if new_due and not is_valid_date(new_due):
            print(f"오류: 기한 형식이 올바르지 않습니다: {args.due!r} (YYYY-MM-DD 실존 날짜)", file=sys.stderr)
            return 1
    changed = []
    if new_title is not None:
        it["title"] = new_title; changed.append("제목")
    if args.description is not None:
        it["description"] = args.description; changed.append("설명")
    if args.status:
        it["status"] = args.status; changed.append(f"상태→{STATUS_LABEL[args.status]}")
        if args.status == "done":
            it["done_at"] = now_iso()
        else:
            it["done_at"] = ""
    if args.priority:
        it["priority"] = args.priority; changed.append(f"우선순위→{PRIORITY_LABEL[args.priority]}")
    if args.owner is not None:
        it["owner"] = args.owner; changed.append("담당")
    if new_due is not None:
        it["due"] = new_due; changed.append("기한")
    if args.note:
        it.setdefault("notes", []).append({"at": now_iso(), "text": args.note})
        changed.append("메모 추가")
    if not changed:
        print("변경할 내용이 없습니다. --status, --note 등 옵션을 지정하세요.", file=sys.stderr)
        return 1
    it["updated_at"] = now_iso()
    save_db(db_path, data)
    print(f"안건 [{it['id']}] 업데이트 완료 ({', '.join(changed)}): {format_item_line(it)}")
    return 0


def cmd_done(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    it = find_item(data, args.id)
    if it is None:
        print(f"오류: ID {args.id}인 안건을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if it["status"] == "done":
        print(f"안건 [{it['id']}]은 이미 완료 상태입니다: {it['title']}")
        return 0
    it["status"] = "done"
    it["done_at"] = now_iso()
    it["updated_at"] = now_iso()
    if args.note:
        it.setdefault("notes", []).append({"at": now_iso(), "text": args.note})
    save_db(db_path, data)
    print(f"안건 완료 처리: {format_item_line(it)} (완료 시각: {it['done_at']})")
    return 0


def build_briefing(data: dict, date_str: str) -> str:
    items = data["items"]
    open_items = sorted([i for i in items if i["status"] != "done"],
                        key=lambda i: (PRIORITY_ORDER[i["priority"]], i["id"]))
    done_items = [i for i in items if i["status"] == "done"]
    blocked = [i for i in open_items if i["status"] == "blocked"]
    in_progress = [i for i in open_items if i["status"] == "in_progress"]
    pending = [i for i in open_items if i["status"] == "pending"]
    high = [i for i in open_items if i["priority"] == "high"]

    lines = []
    lines.append(f"# 루루 크루 일일 브리핑 — {date_str}")
    lines.append("")
    lines.append(f"> 운영·지원부 (부서장 소라) | 생성 시각: {now_iso()}")
    lines.append("")
    lines.append("## 요약")
    lines.append("")
    lines.append(f"- 전체 안건: {len(items)}건")
    lines.append(f"- 남은 안건: {len(open_items)}건 (진행 중 {len(in_progress)} · 대기 {len(pending)} · 막힘 {len(blocked)})")
    lines.append(f"- 우선순위 높음: {len(high)}건")
    lines.append(f"- 완료: {len(done_items)}건")
    lines.append("")

    def section(title, group, empty_msg):
        lines.append(f"## {title}")
        lines.append("")
        if not group:
            lines.append(empty_msg)
            lines.append("")
            return
        for it in group:
            lines.append(f"- **[{it['id']}] {it['title']}** — {STATUS_LABEL[it['status']]} · 우선순위 {PRIORITY_LABEL[it['priority']]}"
                         + (f" · 담당 {it['owner']}" if it.get("owner") else "")
                         + (f" · 기한 {it['due']}" if it.get("due") else ""))
            if it.get("description"):
                lines.append(f"  - {it['description']}")
            if it.get("notes"):
                last = it["notes"][-1]
                lines.append(f"  - 최근 메모 ({last['at']}): {last['text']}")
        lines.append("")

    section("오늘 집중할 안건 (우선순위 높음)", high, "우선순위 높음 안건이 없습니다.")
    section("진행 중", in_progress, "진행 중인 안건이 없습니다.")
    section("대기 중", pending, "대기 중인 안건이 없습니다.")
    section("막힌 안건", blocked, "막힌 안건이 없습니다.")
    section("완료된 안건", done_items, "완료된 안건이 없습니다.")
    lines.append("---")
    lines.append("")
    lines.append("다음 행동: 우선순위 높음 안건부터 루카가 배치를 제안하고, 루안 승인 후 실행한다. (운영 규칙 1)")
    lines.append("")
    return "\n".join(lines)


def cmd_briefing(args) -> int:
    db_path = Path(args.db)
    data = load_db(db_path)
    date_str = args.date or datetime.now(KST).strftime("%Y-%m-%d")
    if not is_valid_date(date_str):
        print(f"오류: 브리핑 날짜 형식이 올바르지 않습니다: {date_str!r} (YYYY-MM-DD 실존 날짜)", file=sys.stderr)
        return 1
    md = build_briefing(data, date_str)
    if args.stdout:
        print(md)
        return 0
    out_path = Path(args.out) if args.out else (DEFAULT_REPORT_DIR / f"briefing-{date_str}.md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    open_count = sum(1 for i in data["items"] if i["status"] != "done")
    print(f"브리핑 생성 완료: {out_path} (남은 안건 {open_count}건 / 전체 {len(data['items'])}건)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agenda_tracker.py", description="루루 크루 안건 관리 및 일일 브리핑 생성")
    p.add_argument("--db", default=str(DEFAULT_DB), help=f"JSON 데이터 파일 경로 (기본값: {DEFAULT_DB})")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("init", help="초기 안건 3건 등록")
    s.add_argument("--force", action="store_true", help="기존 데이터를 지우고 다시 초기화")
    s.set_defaults(func=cmd_init)

    s = sub.add_parser("add", help="새 안건 등록")
    s.add_argument("title", help="안건 제목")
    s.add_argument("--description", default="", help="설명")
    s.add_argument("--priority", choices=VALID_PRIORITY, default="normal", help="우선순위")
    s.add_argument("--owner", default="", help="담당자")
    s.add_argument("--due", default="", help="기한 (YYYY-MM-DD)")
    s.add_argument("--tags", default="", help="쉼표로 구분한 태그")
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("list", help="안건 목록 조회")
    s.add_argument("--status", choices=VALID_STATUS, default=None, help="상태로 필터")
    s.add_argument("--all", action="store_true", help="완료 포함 전체 표시")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("update", help="안건 수정")
    s.add_argument("id", type=int, help="안건 ID")
    s.add_argument("--title", default=None)
    s.add_argument("--description", default=None)
    s.add_argument("--status", choices=VALID_STATUS, default=None)
    s.add_argument("--priority", choices=VALID_PRIORITY, default=None)
    s.add_argument("--owner", default=None)
    s.add_argument("--due", default=None)
    s.add_argument("--note", default=None, help="메모 추가")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("done", help="안건 완료 처리")
    s.add_argument("id", type=int, help="안건 ID")
    s.add_argument("--note", default=None, help="완료 메모")
    s.set_defaults(func=cmd_done)

    s = sub.add_parser("briefing", help="일일 브리핑 마크다운 생성")
    s.add_argument("--date", default=None, help="브리핑 날짜 (YYYY-MM-DD, 기본값: 오늘 KST)")
    s.add_argument("--out", default=None, help="출력 파일 경로")
    s.add_argument("--stdout", action="store_true", help="파일 대신 화면에 출력")
    s.set_defaults(func=cmd_briefing)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
