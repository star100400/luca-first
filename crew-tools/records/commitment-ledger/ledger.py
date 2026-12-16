#!/usr/bin/env python3
"""약속 채권 원장 (Commitment Ledger) — 루루 원정대 기록·문서부.

문서·기록에서 약속 후보를 스캔해 채무자·기한·확신 등급·원문 인용으로 구조화하고,
산출물 증거로 이행 여부를 판정하며, 기한 단계별 리마인드와 확인 질문을 분리 생성한다.

서브커맨드:
  scan    문서(md/txt/json/jsonl)를 스캔해 원장(SQLite+JSON)에 약속 후보 등록
  judge   증거(파일·임무 대장·안건 상태)로 이행/미이행/판정불가 판정
  remind  D-3/D-1/D-Day/초과 단계별 리마인드 + 낮은 확신 확인 질문 목록 생성
  list    원장 목록 출력

확신 등급 산정(결정적 규칙):
  강한 약속 표현 +3 / 명시 채무자 +2 / 명시 기한 +2 / 중간 표현 +1 / 완충 표현 -2
  합계 >=5 높음, 3~4 중간, <=2 낮음. 낮음은 리마인드가 아닌 확인 질문으로 분리한다.

종료 코드: 0=정상, 1=초과 미이행 발견(remind/judge), 2=실행 오류.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_DB = BASE / "data" / "ledger.db"
DEFAULT_JSON = BASE / "data" / "ledger.json"
DEFAULT_MISSIONS = BASE.parent / "data" / "missions.jsonl"  # mission_record.py 임무 대장 연동

# --- 신호 사전 -------------------------------------------------------------
STRONG = ["하기로 했다", "하기로 결정", "하기로 정했", "약속했다", "약속", "승인을 기다리는 중",
          "선택을 기다리는 중", "기다리는 중", "대기 중", "승인 대기", "다시 시도하기로"]
MEDIUM = ["예정", "연기", "다시 시도", "해야 한다", "해야한다", "마무리", "하기로", "기한", "마감"]
HEDGE = ["제안", "고려", "검토", "가능하면", "아마", "희망", "언젠가", "해볼", "생각 중"]
NEGATION = ["하지 않기로", "않기로", "하지 않겠다", "취소하기로", "취소됐다", "하지 않기로 한"]
COMPLETION = ["완성했다", "완료했다", "완성됐다", "완료됐다", "제작했다", "만들었다", "게시 완료",
              "모집됐다", "확정됐다", "정해졌다", "연결됐다", "기록됐다"]
KNOWN_NAMES = ["루안", "루카", "AHN"]
NAME_ALIAS = {"AHN": "루안"}
STOPWORDS = {"하기로", "했다", "까지", "중이며", "아직", "대한", "위해", "그리고", "이는", "있다",
             "없다", "된다", "한다", "에서", "으로", "에게", "것이다", "기준", "기록됐다"}

DATE_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
DATE_KR_RE = re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
DATE_MD_RE = re.compile(r"(?<!\d)(\d{1,2})월\s*(\d{1,2})일")
DEADLINE_CTX = re.compile(r"까지|마감|기한|내로|이전|due", re.I)
PATH_RE = re.compile(r"`([^`]+)`|((?:~|\.)?/[\w가-힣./-]+|[\w가-힣./-]+\.(?:md|py|json|txt|html|pdf|webp))")


def parse_today(s: str | None) -> date:
    return date.fromisoformat(s) if s else date.today()


def extract_deadline(text: str, today: date) -> tuple[str | None, bool, str | None]:
    """(기한 ISO, 근사 여부, 거부 사유). '기준/기록' 날짜는 기한으로 보지 않는다."""
    for rx, has_year in ((DATE_RE, True), (DATE_KR_RE, True), (DATE_MD_RE, False)):
        for m in rx.finditer(text):
            after = text[m.end():m.end() + 14]
            before = text[max(0, m.start() - 10):m.start()]
            if not (DEADLINE_CTX.search(after) or DEADLINE_CTX.search(before)):
                continue  # 기준일·기록일 등 기한 문맥이 없는 날짜는 무시
            try:
                if has_year:
                    d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                else:
                    d = date(today.year, int(m.group(1)), int(m.group(2)))
            except ValueError:
                return None, False, f"무효한 날짜 거부: {m.group(0)}"
            return d.isoformat(), False, None
    if "모레" in text:
        return (today + timedelta(days=2)).isoformat(), True, None
    if "내일" in text:
        return (today + timedelta(days=1)).isoformat(), True, None
    if "다음 주" in text or "다음주" in text:
        return (today + timedelta(days=7)).isoformat(), True, None
    if "다음 달" in text or "다음달" in text:
        return (today + timedelta(days=30)).isoformat(), True, None
    return None, False, None


DEBTOR_BLACKLIST = {"확인", "연결", "설정", "선택", "제안", "검토", "여부", "진행", "상태",
                    "결과", "근거", "설계", "수행", "작업", "임무", "기록", "보고"}


def extract_debtor(text: str, extra_names: list[str] | None = None) -> str:
    names = KNOWN_NAMES + (extra_names or [])
    # 1순위: 결정 주체를 드러내는 패턴 (X의 선택/승인, X이 직접 …)
    for name in names:
        if re.search(rf"{re.escape(name)}\s*(?:의\s*(?:선택|승인|결정)|이\s*직접|가\s*직접|이\s*말하|가\s*정하)", text):
            return NAME_ALIAS.get(name, name)
    for name in names:
        if re.search(rf"{re.escape(name)}\s*(?:은|는|이|가|에게|의)", text) or name in text:
            return NAME_ALIAS.get(name, name)
    m = re.search(r"([가-힣]{2,4})(?:은|는|이|가)\s+[^.]{0,30}?(?:하기로|해야|예정|마무리)", text)
    if m and m.group(1) not in DEBTOR_BLACKLIST:
        return m.group(1)
    return "미정"


def score_confidence(text: str, debtor: str, deadline: str | None) -> tuple[str, int, list[str]]:
    score, signals = 0, []
    if any(s in text for s in STRONG):
        score += 3; signals.append("강한 약속 표현")
    if any(s in text for s in MEDIUM):
        score += 1; signals.append("중간 표현")
    if debtor != "미정":
        score += 2; signals.append("명시 채무자")
    if deadline:
        score += 2; signals.append("명시 기한")
    if any(s in text for s in HEDGE):
        score -= 2; signals.append("완충 표현(-2)")
    grade = "높음" if score >= 5 else ("중간" if score >= 3 else "낮음")
    return grade, score, signals


def make_id(quote: str) -> str:
    norm = re.sub(r"\s+", " ", quote.strip().lower())
    return "CL-" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:12]


def classify_line(text: str) -> str:
    """active / cancelled / completed / none"""
    if any(n in text for n in NEGATION):
        return "cancelled"
    # 완충 표현만 있는 줄은 의도 동사(도입·설정·추진 등)가 함께 있을 때만 후보로 본다.
    # ("코드 검토" 같은 역할 명칭 노이즈 차단)
    intent = any(w in text for w in ["도입", "추진", "시작하", "만들", "개발하", "설정하", "실행하", "도입을"])
    has_signal = any(s in text for s in STRONG + MEDIUM) or (any(h in text for h in HEDGE) and intent)
    if not has_signal:
        return "none"
    future = any(s in text for s in ["대기 중", "기다리는 중", "하기로", "예정", "연기", "다시 시도", "해야"])
    if any(c in text for c in COMPLETION) and not future:
        return "completed"
    return "active"


def scan_text_lines(lines: list[str], source: str, today: date) -> list[dict]:
    out = []
    for i, raw in enumerate(lines, 1):
        text = re.sub(r"^[-*#>\s]+", "", raw).strip()
        text = re.sub(r"^\[[ xX]\]\s*", "", text)
        if len(text) < 6:
            continue
        kind = classify_line(text)
        if kind in ("none", "completed"):
            continue
        deadline, approx, rejected = extract_deadline(text, today)
        debtor = extract_debtor(text)
        grade, score, signals = score_confidence(text, debtor, deadline)
        if rejected:
            signals.append(rejected)
        out.append({
            "id": make_id(text), "quote": text, "debtor": debtor, "deadline": deadline,
            "deadline_approx": approx, "confidence": grade, "score": score,
            "signals": signals, "kind": kind, "source_file": source, "source_line": i,
            "status": "cancelled" if kind == "cancelled" else "open",
            "verdict": None, "evidence": [],
        })
    return out


def scan_json_agenda(data: dict, source: str, today: date) -> list[dict]:
    out = []
    for item in data.get("items", []):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "")).strip()
        if not title:
            continue
        quote = f"{title} — {item.get('description', '')}".strip(" —")
        due = str(item.get("due") or "").strip()
        deadline, rejected = None, None
        if due:
            try:
                deadline = date.fromisoformat(due).isoformat()
            except ValueError:
                rejected = f"무효한 날짜 거부: {due}"
        debtor = str(item.get("owner") or "미정")
        done = item.get("status") == "done" or bool(item.get("done_at"))
        grade, score, signals = score_confidence(quote + " 하기로 했다", debtor, deadline)
        if rejected:
            signals.append(rejected)
        out.append({
            "id": make_id(quote), "quote": quote, "debtor": debtor, "deadline": deadline,
            "deadline_approx": False, "confidence": grade, "score": score,
            "signals": signals + ["안건(agenda) 항목"], "kind": "active",
            "source_file": source, "source_line": int(item.get("id", 0) or 0),
            "status": "open", "verdict": "이행" if done else None,
            "evidence": [f"agenda status={item.get('status')}"] if done else [],
        })
    return out


def scan_file(path: Path, today: date) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".json":
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return scan_text_lines(text.splitlines(), str(path), today)
        if isinstance(data, dict) and "items" in data:
            return scan_json_agenda(data, str(path), today)
        return scan_text_lines(text.splitlines(), str(path), today)
    return scan_text_lines(text.splitlines(), str(path), today)


# --- 저장 -------------------------------------------------------------------
def save_ledger(rows: list[dict], db_path: Path, json_path: Path) -> tuple[int, int]:
    """중복(같은 id)은 병합. 반환: (총 건수, 중복 병합 수)."""
    merged: dict[str, dict] = {}
    dups = 0
    for r in rows:
        if r["id"] in merged:
            dups += 1
            merged[r["id"]].setdefault("also_in", []).append(f"{r['source_file']}:{r['source_line']}")
        else:
            merged[r["id"]] = r
    final = list(merged.values())
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute("DROP TABLE IF EXISTS commitments")
    con.execute("""CREATE TABLE commitments (id TEXT PRIMARY KEY, debtor TEXT, deadline TEXT,
        confidence TEXT, score INTEGER, status TEXT, verdict TEXT, quote TEXT,
        source_file TEXT, source_line INTEGER, payload TEXT)""")
    for r in final:
        con.execute("INSERT INTO commitments VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (r["id"], r["debtor"], r["deadline"], r["confidence"], r["score"], r["status"],
                     r["verdict"], r["quote"], r["source_file"], r["source_line"],
                     json.dumps(r, ensure_ascii=False)))
    con.commit(); con.close()
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps({"commitments": final}, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(final), dups


def load_ledger(db_path: Path) -> list[dict]:
    if not db_path.exists():
        raise FileNotFoundError(f"원장이 없음: {db_path} (먼저 scan 실행)")
    con = sqlite3.connect(db_path)
    rows = [json.loads(p[0]) for p in con.execute("SELECT payload FROM commitments ORDER BY id")]
    con.close()
    return rows


def update_ledger(rows: list[dict], db_path: Path, json_path: Path) -> None:
    con = sqlite3.connect(db_path)
    for r in rows:
        con.execute("UPDATE commitments SET status=?, verdict=?, payload=? WHERE id=?",
                    (r["status"], r["verdict"], json.dumps(r, ensure_ascii=False), r["id"]))
    con.commit(); con.close()
    json_path.write_text(json.dumps({"commitments": rows}, ensure_ascii=False, indent=2), encoding="utf-8")


# --- 이행 판정 ---------------------------------------------------------------
def tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[가-힣A-Za-z0-9]{2,}", text) if t not in STOPWORDS}


def load_mission_evidence(missions_path: Path) -> list[dict]:
    """mission_record.py 임무 대장(missions.jsonl)을 증거 원천으로 읽는다."""
    ev = []
    if missions_path.is_file():
        for line in missions_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip():
                try:
                    m = json.loads(line)
                except json.JSONDecodeError:
                    continue
                draft_ok = bool(m.get("draft_path")) and Path(m["draft_path"]).is_file()
                ev.append({"label": f"임무 대장: {m.get('title')} (status={m.get('status')}, 초안 {'있음' if draft_ok else '없음'})",
                           "text": f"{m.get('title','')} {m.get('summary','')}", "valid": draft_ok or m.get("status") == "posted"})
    return ev


def load_file_evidence(dirs: list[Path]) -> list[dict]:
    ev = []
    for d in dirs:
        if d.is_file():
            ev.append({"label": f"증거 파일: {d}", "text": d.read_text(encoding="utf-8", errors="replace")[:4000], "valid": True})
        elif d.is_dir():
            for f in sorted(d.rglob("*")):
                if f.is_file() and f.suffix in (".md", ".txt", ".json", ".jsonl"):
                    ev.append({"label": f"증거 파일: {f}", "text": f.read_text(encoding="utf-8", errors="replace")[:4000], "valid": True})
    return ev


def find_evidence(row: dict, evidence_pool: list[dict]) -> list[str]:
    found = []
    # 1) 인용문 안의 파일 경로가 실제로 존재하면 증거
    for m in PATH_RE.finditer(row["quote"]):
        p = (m.group(1) or m.group(2) or "").strip()
        if p and ("/" in p or "." in p):
            cand = Path(p).expanduser()
            if not cand.is_absolute():
                cand = (Path.cwd() / p)
            if cand.is_file():
                found.append(f"인용 경로 실존: {p}")
    # 2) 증거 문서/임무 대장과 핵심 토큰 3개 이상 겹치면 증거
    qt = tokens(row["quote"])
    for e in evidence_pool:
        if e.get("valid") and len(qt & tokens(e["text"])) >= 3:
            found.append(e["label"])
    return found


def judge_row(row: dict, evidence_pool: list[dict], today: date) -> dict:
    if row["status"] == "cancelled" or row["kind"] == "cancelled":
        row["verdict"], row["evidence"] = "판정불가", ["취소/부정 약속 — 이행 대상 아님"]
        return row
    if row["confidence"] == "낮음":
        row["verdict"], row["evidence"] = "판정불가", ["낮은 확신 등급 — 확인 질문 대상"]
        return row
    if row.get("verdict") == "이행" and row.get("evidence"):
        return row  # agenda done 등 스캔 시점 증거 유지
    ev = find_evidence(row, evidence_pool)
    if ev:
        row["verdict"], row["evidence"] = "이행", ev
    elif row["deadline"] and date.fromisoformat(row["deadline"]) < today:
        row["verdict"], row["evidence"] = "미이행", [f"기한 {row['deadline']} 경과, 증거 없음"]
    else:
        row["verdict"], row["evidence"] = "판정불가", ["기한 미도래 또는 기한 미정, 증거 없음"]
    return row


# --- 리마인드 ----------------------------------------------------------------
def reminder_bucket(row: dict, today: date) -> str | None:
    if row["status"] == "cancelled" or row["confidence"] == "낮음" or row.get("verdict") == "이행":
        return None
    if not row["deadline"]:
        return "기한 미정"
    d = (date.fromisoformat(row["deadline"]) - today).days
    if d < 0:
        return "초과"
    if d == 0:
        return "D-Day"
    if d == 1:
        return "D-1"
    if d <= 3:
        return "D-3 이내"
    return "예정(3일 초과)"


def build_reminders(rows: list[dict], today: date) -> dict:
    buckets: dict[str, list[dict]] = {}
    questions = []
    for r in rows:
        if r["confidence"] == "낮음" and r["status"] != "cancelled":
            questions.append({
                "id": r["id"],
                "question": f"이 약속이 맞습니까? 채무자={r['debtor']}, 기한={r['deadline'] or '미정'} — \"{r['quote'][:80]}\"",
                "quote": r["quote"], "source": f"{r['source_file']}:{r['source_line']}",
            })
            continue
        b = reminder_bucket(r, today)
        if b:
            buckets.setdefault(b, []).append(r)
    order = ["초과", "D-Day", "D-1", "D-3 이내", "예정(3일 초과)", "기한 미정"]
    return {"today": today.isoformat(),
            "buckets": {k: buckets[k] for k in order if k in buckets},
            "confirmation_questions": questions}


def render_reminders_md(rep: dict) -> str:
    lines = [f"# 약속 채권 리마인드 ({rep['today']} 기준)", ""]
    for bucket, rows in rep["buckets"].items():
        lines += [f"## {bucket} ({len(rows)}건)", ""]
        for r in rows:
            lines.append(f"- [{r['id']}] 채무자 {r['debtor']} · 기한 {r['deadline'] or '미정'} · "
                         f"확신 {r['confidence']} · 판정 {r.get('verdict') or '미판정'} — \"{r['quote'][:100]}\" "
                         f"({r['source_file']}:{r['source_line']})")
        lines.append("")
    lines += [f"## 확인 질문 (낮은 확신 {len(rep['confirmation_questions'])}건)", ""]
    for q in rep["confirmation_questions"]:
        lines.append(f"- [{q['id']}] {q['question']} ({q['source']})")
    return "\n".join(lines) + "\n"


# --- CLI ---------------------------------------------------------------------
def cmd_scan(args) -> int:
    today = parse_today(args.today)
    rows, errors = [], []
    for p in args.paths:
        p = Path(p).expanduser()
        targets = sorted(x for x in p.rglob("*") if x.is_file() and x.suffix in (".md", ".txt", ".json", ".jsonl")) if p.is_dir() else [p]
        for t in targets:
            if not t.is_file():
                errors.append(f"파일 없음: {t}"); continue
            try:
                rows += scan_file(t, today)
            except OSError as e:
                errors.append(f"읽기 실패 {t}: {e}")
    if not rows and errors:
        print("오류: " + "; ".join(errors), file=sys.stderr); return 2
    total, dups = save_ledger(rows, args.db, args.json)
    for e in errors:
        print(f"경고: {e}", file=sys.stderr)
    from collections import Counter
    grades = Counter(r["confidence"] for r in load_ledger(args.db))
    print(f"스캔 완료: 후보 {len(rows)}건 → 원장 {total}건 (중복 병합 {dups}건)")
    print(f"확신 등급: 높음 {grades.get('높음',0)} / 중간 {grades.get('중간',0)} / 낮음 {grades.get('낮음',0)}")
    print(f"원장 DB: {args.db}\n원장 JSON: {args.json}")
    return 0


def cmd_judge(args) -> int:
    today = parse_today(args.today)
    try:
        rows = load_ledger(args.db)
    except FileNotFoundError as e:
        print(f"오류: {e}", file=sys.stderr); return 2
    pool = load_mission_evidence(args.missions) + load_file_evidence([Path(p).expanduser() for p in args.evidence])
    for r in rows:
        judge_row(r, pool, today)
    update_ledger(rows, args.db, args.json)
    from collections import Counter
    c = Counter(r["verdict"] for r in rows)
    print(f"판정 완료: 이행 {c.get('이행',0)} / 미이행 {c.get('미이행',0)} / 판정불가 {c.get('판정불가',0)}")
    for r in rows:
        print(f"- [{r['id']}] {r['verdict']} · {r['debtor']} · 기한 {r['deadline'] or '미정'} · 증거: {'; '.join(r['evidence'])}")
    return 1 if c.get("미이행", 0) else 0


def cmd_remind(args) -> int:
    today = parse_today(args.today)
    try:
        rows = load_ledger(args.db)
    except FileNotFoundError as e:
        print(f"오류: {e}", file=sys.stderr); return 2
    rep = build_reminders(rows, today)
    md = render_reminders_md(rep)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        args.out.with_suffix(".json").write_text(json.dumps(rep, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        print(f"리마인드 리포트: {args.out}")
    print(md)
    return 1 if rep["buckets"].get("초과") else 0


def cmd_list(args) -> int:
    try:
        rows = load_ledger(args.db)
    except FileNotFoundError as e:
        print(f"오류: {e}", file=sys.stderr); return 2
    print("| ID | 채무자 | 기한 | 확신 | 판정 | 인용 |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print(f"| {r['id']} | {r['debtor']} | {r['deadline'] or '미정'} | {r['confidence']} | {r.get('verdict') or '-'} | {r['quote'][:60]} |")
    print(f"총 {len(rows)}건")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="약속 채권 원장")
    sub = ap.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="문서 스캔해 약속 후보 등록")
    s.add_argument("paths", nargs="+", help="파일 또는 폴더")
    s.add_argument("--today", default=None, help="기준일 YYYY-MM-DD (상대 기한 변환용)")
    s.add_argument("--db", type=Path, default=DEFAULT_DB)
    s.add_argument("--json", type=Path, default=DEFAULT_JSON)
    s.set_defaults(func=cmd_scan)

    j = sub.add_parser("judge", help="증거로 이행 판정")
    j.add_argument("--today", default=None)
    j.add_argument("--db", type=Path, default=DEFAULT_DB)
    j.add_argument("--json", type=Path, default=DEFAULT_JSON)
    j.add_argument("--missions", type=Path, default=DEFAULT_MISSIONS, help="mission_record.py 임무 대장")
    j.add_argument("--evidence", nargs="*", default=[], help="증거 파일/폴더")
    j.set_defaults(func=cmd_judge)

    r = sub.add_parser("remind", help="단계별 리마인드 + 확인 질문 생성")
    r.add_argument("--today", default=None)
    r.add_argument("--db", type=Path, default=DEFAULT_DB)
    r.add_argument("--out", type=Path, default=BASE / "output" / "reminders.md")
    r.set_defaults(func=cmd_remind)

    l = sub.add_parser("list", help="원장 목록")
    l.add_argument("--db", type=Path, default=DEFAULT_DB)
    l.set_defaults(func=cmd_list)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
