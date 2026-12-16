#!/usr/bin/env python3
"""루루 크루 임무 기록 도구 (기록·문서부).

임무 정보(제목·부서·결과 요약)를 받아
  1) Notion 회의록 초안 마크다운
  2) 모험 일지 항목 (adventure_log.md 에 누적)
  3) 임무 대장 (missions.jsonl) 한 줄
을 생성한다. 실제 Notion 게시는 --post 를 줬을 때만 notion-cli 로 수행한다.

서브커맨드:
  create  임무 기록 초안 생성 (+ --post 시 Notion 게시)
  check   기록 없는 임무 점검: 대장에 있으나 초안/일지/게시가 빠진 항목을 보고
  list    대장의 임무 목록 표 출력

종료 코드: 0=정상(점검 통과 포함), 1=점검에서 누락 발견 또는 게시 실패, 2=실행 오류.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_OUT_DIR = BASE / "output" / "missions"
DEFAULT_LEDGER = BASE / "data" / "missions.jsonl"
DEFAULT_LOG = BASE / "data" / "adventure_log.md"
DEFAULT_NOTION_CLI = "/opt/hatch/bin/notion-cli"
MEETING_PAGE_ID = "438229e1-2e6b-8142-802f-d0900ebc8e9d"  # 루루 크루 회의 기록 페이지

DEPARTMENTS = ["지휘부", "정보탐색부", "코드 작성부", "디자인·영상부",
               "기록·문서부", "음악·콘텐츠부", "운영·지원부"]


def slugify(title: str) -> str:
    s = re.sub(r"[^0-9A-Za-z가-힣]+", "-", title).strip("-")
    return s or "mission"


def load_ledger(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise ValueError(f"대장 {path} {i}행 JSON 파싱 실패: {e}") from e
        if not isinstance(row, dict):
            raise ValueError(f"대장 {path} {i}행이 JSON 객체가 아님: {line[:80]}")
        rows.append(row)
    return rows


def append_ledger(path: Path, entry: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def split_items(value: str | None) -> list[str]:
    if not value:
        return []
    return [v.strip() for v in re.split(r"[;\n]", value) if v.strip()]


def render_meeting_draft(e: dict) -> str:
    decisions = e.get("decisions") or ["(미정 — 회의에서 확정)"]
    actions = e.get("actions") or ["(미정)"]
    lines = [
        f"# 회의록 초안 — {e['title']}",
        "",
        f"- 날짜: {e['date']}",
        f"- 담당 부서: {e['dept']}",
        f"- 참석자: {', '.join(e['attendees']) if e['attendees'] else '(미정)'}",
        f"- 기록 담당: 기록·문서부 (지아 — 회의 기록)",
        "",
        "## 임무 개요",
        "",
        e["summary"],
        "",
        "## 결정 사항",
        "",
        *[f"- {d}" for d in decisions],
        "",
        "## 후속 조치",
        "",
        *[f"- [ ] {a}" for a in actions],
        "",
        "## 검수",
        "",
        "- 부서장 보고 → 루카 검수 → 루안 최종 보고 흐름을 따른다.",
        "",
    ]
    return "\n".join(lines)


def render_log_entry(e: dict) -> str:
    return "\n".join([
        f"## {e['date']} — {e['title']}",
        "",
        f"- 담당 부서: {e['dept']}",
        f"- 결과 요약: {e['summary']}",
        f"- 회의록 초안: `{e['draft_path']}`",
        f"- Notion 게시: {e.get('notion_url') or '미게시 (초안 단계)'}",
        "",
    ])


def append_log(path: Path, entry_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text("# 루루 원정대 모험 일지\n\n모든 임무와 결과는 기록·문서부가 이곳에 남긴다.\n\n",
                        encoding="utf-8")
    with path.open("a", encoding="utf-8") as f:
        f.write(entry_text)


def post_to_notion(notion_cli: str, parent_page_id: str, title: str, content: str) -> str:
    """notion-create-pages 로 회의록 페이지를 만들고 URL(또는 원문 일부)을 돌려준다."""
    args = {
        "parent": {"type": "page_id", "page_id": parent_page_id},
        "pages": [{"properties": {"title": title}, "content": content}],
        "allow_async": False,
    }
    proc = subprocess.run(
        [notion_cli, "call-tool", "--name", "notion-create-pages",
         "--arguments-json", json.dumps(args, ensure_ascii=False)],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"notion-cli 종료 코드 {proc.returncode}: {proc.stderr.strip()[:400]}")
    data = json.loads(proc.stdout)
    blob = json.dumps(data, ensure_ascii=False)
    m = re.search(r"https://(?:app\.)?notion\.(?:com|so)/[^\s\"']+", blob)
    return m.group(0) if m else blob[:500]


def cmd_create(args: argparse.Namespace) -> int:
    args.title = (args.title or "").strip()
    args.summary = (args.summary or "").strip()
    args.dept = (args.dept or "").strip()
    if not args.title or not args.summary:
        print("오류: 제목과 결과 요약은 공백일 수 없음", file=sys.stderr)
        return 2
    if args.dept not in DEPARTMENTS:
        print(f"오류: 알 수 없는 부서 '{args.dept}'. 가능: {', '.join(DEPARTMENTS)}", file=sys.stderr)
        return 2
    try:
        mission_date = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print(f"오류: 날짜 형식이 잘못됨: {args.date} (YYYY-MM-DD)", file=sys.stderr)
        return 2

    entry = {
        "id": f"{mission_date.isoformat()}-{slugify(args.title)}",
        "title": args.title,
        "dept": args.dept,
        "summary": args.summary,
        "date": mission_date.isoformat(),
        "attendees": split_items(args.attendees.replace(",", ";") if args.attendees else None),
        "decisions": split_items(args.decisions),
        "actions": split_items(args.actions),
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "status": "draft",
        "notion_url": None,
    }

    try:
        existing = load_ledger(args.ledger)
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    if any(r.get("id") == entry["id"] for r in existing):
        print(f"오류: 같은 임무 ID가 이미 대장에 있음: {entry['id']}", file=sys.stderr)
        return 2

    args.out_dir.mkdir(parents=True, exist_ok=True)
    draft_path = args.out_dir / f"{entry['id']}-meeting-draft.md"
    entry["draft_path"] = str(draft_path)
    entry["log_path"] = str(args.log)
    draft_text = render_meeting_draft(entry)
    draft_path.write_text(draft_text, encoding="utf-8")

    exit_code = 0
    if args.post:
        try:
            url = post_to_notion(args.notion_cli, args.notion_parent,
                                 f"회의록 — {args.title} ({entry['date']})", draft_text)
            entry["notion_url"] = url
            entry["status"] = "posted"
            print(f"Notion 게시 완료: {url}")
        except Exception as e:
            entry["status"] = "post_failed"
            entry["post_error"] = str(e)
            print(f"Notion 게시 실패: {e}", file=sys.stderr)
            exit_code = 1
    else:
        print("Notion 게시 생략 (--post 없음). 초안만 생성했다.")

    append_log(args.log, render_log_entry(entry))
    append_ledger(args.ledger, entry)

    print(f"임무 ID: {entry['id']}")
    print(f"회의록 초안: {draft_path}")
    print(f"모험 일지: {args.log} (항목 추가)")
    print(f"임무 대장: {args.ledger} (1줄 추가, 상태={entry['status']})")
    print("--- 회의록 초안 미리보기 ---")
    print(draft_text)
    return exit_code


NOTION_URL_RE = re.compile(r"^https://(?:app\.)?notion\.(?:com|so)/\S+$")
STATUSES = ("draft", "posted", "post_failed")


def parse_log_headings(path: Path) -> dict[tuple[str, str], list[str]]:
    """모험 일지를 (날짜, 제목) -> 항목 본문 목록으로 파싱한다. 제목 부분 문자열 오인을 막는다."""
    headings: dict[tuple[str, str], list[str]] = {}
    if not path.is_file():
        return headings
    current_key: tuple[str, str] | None = None
    buf: list[str] = []

    def flush():
        if current_key is not None:
            headings.setdefault(current_key, []).append("\n".join(buf))

    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^## (\d{4}-\d{2}-\d{2}) — (.+)$", line)
        if m:
            flush()
            current_key = (m.group(1), m.group(2).strip())
            buf = [line]
        elif current_key is not None:
            buf.append(line)
    flush()
    return headings


def check_entry(e: dict, dup_ids: frozenset | set = frozenset()) -> list[str]:
    """임무 한 건의 기록 누락·무효 목록. 비어 있으면 기록 완비."""
    missing = []
    title, dept, summary, date_str = e.get("title"), e.get("dept"), e.get("summary"), e.get("date")
    for field in ("title", "dept", "summary", "date"):
        if not e.get(field):
            missing.append(f"필수 필드 누락: {field}")
    # 필드 값 무효 검사
    if dept and dept not in DEPARTMENTS:
        missing.append(f"부서 값 무효: {dept}")
    date_ok = False
    if date_str:
        try:
            date.fromisoformat(date_str)
            date_ok = True
        except (ValueError, TypeError):
            missing.append(f"날짜 값 무효: {date_str}")
    if title and date_ok:
        expected_id = f"{date_str}-{slugify(title)}"
        if e.get("id") != expected_id:
            missing.append(f"임무 ID 불일치(기대 {expected_id})")
    if e.get("id") in dup_ids:
        missing.append("대장 내 중복 임무 ID")
    status = e.get("status")
    if status not in STATUSES:
        missing.append(f"상태 값 무효: {status}")
    if status == "posted" and not NOTION_URL_RE.match(e.get("notion_url") or ""):
        missing.append("Notion URL 형식 무효")
    if status == "post_failed":
        missing.append("Notion 게시 실패 상태")
    # 회의록 초안: 존재 + 내용 일치
    draft = e.get("draft_path")
    if not draft or not Path(draft).is_file():
        missing.append("회의록 초안 파일 없음")
    else:
        try:
            draft_text = Path(draft).read_text(encoding="utf-8")
        except OSError as ex:
            missing.append(f"회의록 초안 읽기 실패({ex})")
            draft_text = None
        if draft_text is not None:
            pieces = []
            if title and f"# 회의록 초안 — {title}" not in draft_text:
                pieces.append("제목")
            if date_str and f"- 날짜: {date_str}" not in draft_text:
                pieces.append("날짜")
            if dept and f"- 담당 부서: {dept}" not in draft_text:
                pieces.append("부서")
            if summary and summary not in draft_text:
                pieces.append("요약")
            if pieces:
                missing.append(f"회의록 초안 내용 불일치({', '.join(pieces)})")
    # 모험 일지: (날짜, 제목) 제목줄 정확 일치 + 항목 본문 일치
    log = e.get("log_path")
    if not log or not Path(log).is_file():
        missing.append("모험 일지 파일 없음")
    elif title and date_str:
        blocks = parse_log_headings(Path(log)).get((date_str, title), [])
        if not blocks:
            missing.append("모험 일지에 해당 임무 항목 없음")
        elif len(blocks) > 1:
            missing.append("모험 일지 항목 중복")
        else:
            block = blocks[0]
            if draft and draft not in block:
                missing.append("모험 일지 항목의 초안 경로 불일치")
            if summary and summary not in block:
                missing.append("모험 일지 항목의 요약 불일치")
            if dept and f"담당 부서: {dept}" not in block:
                missing.append("모험 일지 항목의 부서 불일치")
    return missing


def cmd_check(args: argparse.Namespace) -> int:
    try:
        rows = load_ledger(args.ledger)
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    lines = ["# 기록 없는 임무 점검 리포트", ""]
    lines.append(f"- 대장: `{args.ledger}` / 임무 {len(rows)}건")
    lines.append("")
    lines.append("| 임무 ID | 제목 | 부서 | 상태 | 기록 상태 |")
    lines.append("|---|---|---|---|---|")
    dup_ids = {i for i, c in Counter(r.get("id") for r in rows).items() if c > 1}
    bad = 0
    for e in rows:
        missing = check_entry(e, dup_ids)
        if missing:
            bad += 1
            state = "누락: " + "; ".join(missing)
        else:
            state = "기록 완비" if e.get("status") == "posted" else "초안 기록 있음 (Notion 미게시)"
        lines.append(f"| {e.get('id','?')} | {e.get('title','?')} | {e.get('dept','?')} "
                     f"| {e.get('status','?')} | {state} |")
    # 고아 기록: 대장에 없는데 초안 파일/일지 항목만 남은 경우
    orphan_problems: list[str] = []
    referenced = {str(Path(r["draft_path"]).resolve()) for r in rows if r.get("draft_path")}
    if args.out_dir.is_dir():
        for f in sorted(args.out_dir.glob("*-meeting-draft.md")):
            if str(f.resolve()) not in referenced:
                orphan_problems.append(f"고아 초안 파일: {f.name} (대장에 없음)")
    ledger_keys = {(r.get("date"), r.get("title")) for r in rows}
    for (d, t) in sorted(parse_log_headings(args.log)):
        if (d, t) not in ledger_keys:
            orphan_problems.append(f"고아 일지 항목: {d} — {t} (대장에 없음)")
    if orphan_problems:
        lines.append("")
        lines.append("## 고아 기록")
        lines.append("")
        for p in orphan_problems:
            lines.append(f"- {p}")
    total_bad = bad + len(orphan_problems)
    lines.append("")
    lines.append(f"판정: {'기록 누락 없음' if total_bad == 0 else f'기록 누락 {total_bad}건'}")
    report = "\n".join(lines) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"점검 리포트: {args.out}")
    print(report)
    return 0 if total_bad == 0 else 1


def cmd_list(args: argparse.Namespace) -> int:
    try:
        rows = load_ledger(args.ledger)
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    print("| 날짜 | 임무 ID | 제목 | 부서 | 상태 |")
    print("|---|---|---|---|---|")
    for e in rows:
        print(f"| {e.get('date','')} | {e.get('id','')} | {e.get('title','')} "
              f"| {e.get('dept','')} | {e.get('status','')} |")
    print(f"총 {len(rows)}건")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="루루 크루 임무 기록 도구")
    sub = ap.add_subparsers(dest="command", required=True)

    c = sub.add_parser("create", help="임무 기록 초안 생성")
    c.add_argument("--title", required=True)
    c.add_argument("--dept", required=True, help=" / ".join(DEPARTMENTS))
    c.add_argument("--summary", required=True, help="결과 요약")
    c.add_argument("--date", default=None, help="YYYY-MM-DD (기본: 오늘)")
    c.add_argument("--attendees", default=None, help="참석자, 쉼표 또는 세미콜론 구분")
    c.add_argument("--decisions", default=None, help="결정 사항, 세미콜론 구분")
    c.add_argument("--actions", default=None, help="후속 조치, 세미콜론 구분")
    c.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    c.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    c.add_argument("--log", type=Path, default=DEFAULT_LOG)
    c.add_argument("--post", action="store_true", help="Notion에 실제로 게시한다 (없으면 초안만)")
    c.add_argument("--notion-cli", default=DEFAULT_NOTION_CLI)
    c.add_argument("--notion-parent", default=MEETING_PAGE_ID, help="게시할 부모 페이지 ID")
    c.set_defaults(func=cmd_create)

    k = sub.add_parser("check", help="기록 없는 임무 점검")
    k.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    k.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR,
                   help="고아 초안 파일 점검 대상 폴더")
    k.add_argument("--log", type=Path, default=DEFAULT_LOG,
                   help="고아 일지 항목 점검 대상 모험 일지")
    k.add_argument("--out", type=Path, default=BASE / "output" / "mission_check_report.md")
    k.set_defaults(func=cmd_check)

    l = sub.add_parser("list", help="임무 목록 출력")
    l.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    l.set_defaults(func=cmd_list)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
