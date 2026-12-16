#!/usr/bin/env python3
"""결정 계보 탐정 (Decision Lineage Detective) — 루루 원정대 기록·문서부.

결정을 "왜 그렇게 정했는가"까지 포함해 기록하고, 옛 결정이 새 결정으로
대체되는 계보(superseded 링크)를 추적하며, 재검토 시점이 온 결정을
재투표 안건으로 올려준다.

결정 스키마 (JSON 저장):
  id, title, date, status(active|superseded)
  context            맥락 — 왜 이 결정이 필요했는가
  chosen             선택지 중 채택한 것
  options_considered 검토한 선택지 목록
  rejected_alternatives [{option, reason}] 탈락 대안과 이유
  accepted_downsides 수용한 단점 목록
  valid_until        유효기간 (YYYY-MM-DD, 없으면 무기한)
  revisit_conditions [{kind: keyword|date|manual, keyword, description}]
  supersedes         이 결정이 대체한 옛 결정 ID (없으면 null)
  superseded_by      이 결정을 대체한 새 결정 ID (자동 유지)
  source {path, quote, line, verified}  원문 출처와 인용 검증 결과

서브커맨드:
  add             결정 수동 등록 (--supersedes 로 계보 연결)
  extract         마크다운 문서에서 결정 문장 후보 추출 + 원문 인용 검증
  verify          저장된 결정의 인용이 원문에 실제 존재하는지 재검증
  link            기존 결정끼리 superseded 링크 연결
  report          계보 그래프/트리 리포트 (마크다운)
  revisit         유효기간 만료·재검토 키워드 충족 결정의 재투표 안건 목록
  import-missions mission_record.py 임무 대장(missions.jsonl)의 decisions 가져오기
  list / show     목록·상세 조회

종료 코드: 0=정상, 1=검증/재검토에서 문제·안건 발견(verify 실패), 2=실행 오류.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
DEFAULT_STORE = BASE / "data" / "decisions.json"
DEFAULT_MISSION_LEDGER = BASE.parent / "data" / "missions.jsonl"

STATUSES = ("active", "superseded")
REVISIT_KINDS = ("keyword", "date", "manual")


# ---------------------------------------------------------------- 저장소
def load_store(path: Path) -> dict:
    if not path.exists():
        return {"version": 1, "decisions": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"저장소 JSON 파싱 실패: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("decisions"), list):
        raise ValueError("저장소 형식이 잘못됨: {decisions: [...]} 필요")
    return data


def save_store(path: Path, store: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def slugify(title: str) -> str:
    s = re.sub(r"[^0-9A-Za-z가-힣]+", "-", title).strip("-")
    return s[:40] or "decision"


def make_id(store: dict, d: date, title: str) -> str:
    base = f"D-{d.strftime('%Y%m%d')}-{slugify(title)}"
    ids = {x["id"] for x in store["decisions"]}
    if base not in ids:
        return base
    n = 2
    while f"{base}-{n}" in ids:
        n += 1
    return f"{base}-{n}"


# ---------------------------------------------------------------- 스키마 검증
def validate_decision(d: dict, store: dict | None = None) -> list[str]:
    """결정 레코드의 스키마 위반 목록. 비어 있으면 유효."""
    errs: list[str] = []
    for field in ("title", "context", "chosen"):
        if not str(d.get(field) or "").strip():
            errs.append(f"필수 필드 누락/공백: {field}")
    # 날짜
    ddate = None
    try:
        ddate = date.fromisoformat(str(d.get("date") or ""))
    except ValueError:
        errs.append(f"date 형식 무효: {d.get('date')} (YYYY-MM-DD)")
    vu = d.get("valid_until")
    if vu:
        try:
            vud = date.fromisoformat(str(vu))
            if ddate and vud < ddate:
                errs.append("valid_until이 결정일보다 이전임")
        except ValueError:
            errs.append(f"valid_until 형식 무효: {vu}")
    # 목록 필드 타입
    for field in ("options_considered", "accepted_downsides"):
        if not isinstance(d.get(field, []), list):
            errs.append(f"{field}는 목록이어야 함")
    # 탈락 대안: option+reason 모두 필수
    ra = d.get("rejected_alternatives", [])
    if not isinstance(ra, list):
        errs.append("rejected_alternatives는 목록이어야 함")
    else:
        for i, alt in enumerate(ra):
            if not isinstance(alt, dict) or not str(alt.get("option") or "").strip():
                errs.append(f"rejected_alternatives[{i}].option 누락")
            elif not str(alt.get("reason") or "").strip():
                errs.append(f"rejected_alternatives[{i}] '{alt.get('option')}'의 탈락 이유 누락")
        chosen = str(d.get("chosen") or "").strip()
        for alt in ra:
            if isinstance(alt, dict) and str(alt.get("option") or "").strip() == chosen and chosen:
                errs.append("채택한 선택지가 탈락 대안에도 들어 있음")
    # 재검토 조건
    rc = d.get("revisit_conditions", [])
    if not isinstance(rc, list):
        errs.append("revisit_conditions는 목록이어야 함")
    else:
        for i, cond in enumerate(rc):
            if not isinstance(cond, dict) or cond.get("kind") not in REVISIT_KINDS:
                errs.append(f"revisit_conditions[{i}].kind 무효: {cond.get('kind') if isinstance(cond, dict) else cond}")
            elif cond["kind"] == "keyword" and not str(cond.get("keyword") or "").strip():
                errs.append(f"revisit_conditions[{i}] keyword 조건인데 keyword 없음")
    if d.get("status", "active") not in STATUSES:
        errs.append(f"status 무효: {d.get('status')}")
    # supersedes 참조 무결성 (store가 있을 때)
    sup = d.get("supersedes")
    if sup:
        if d.get("id") and sup == d["id"]:
            errs.append("자기 자신을 supersedes 할 수 없음")
        if store is not None:
            ids = {x["id"] for x in store["decisions"]}
            if sup not in ids:
                errs.append(f"supersedes 대상이 저장소에 없음: {sup}")
            else:
                # 순환 검사: sup에서 supersedes를 따라가다 자기 자신에 닿으면 순환
                by_id = {x["id"]: x for x in store["decisions"]}
                seen, cur = set(), sup
                while cur:
                    if d.get("id") and cur == d["id"]:
                        errs.append("supersedes 순환 발생")
                        break
                    if cur in seen:
                        break
                    seen.add(cur)
                    cur = by_id.get(cur, {}).get("supersedes")
    return errs


def add_decision(store: dict, d: dict) -> dict:
    """검증 후 저장소에 추가하고 superseded 링크를 양방향으로 유지한다."""
    if not d.get("id"):
        d["id"] = make_id(store, date.fromisoformat(d["date"]), d["title"])
    if any(x["id"] == d["id"] for x in store["decisions"]):
        raise ValueError(f"중복 결정 ID: {d['id']}")
    d.setdefault("status", "active")
    d.setdefault("superseded_by", None)
    d.setdefault("created_at", datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"))
    errs = validate_decision(d, store)
    if errs:
        raise ValueError("; ".join(errs))
    store["decisions"].append(d)
    if d.get("supersedes"):
        old = next(x for x in store["decisions"] if x["id"] == d["supersedes"])
        old["status"] = "superseded"
        old["superseded_by"] = d["id"]
    return d


# ---------------------------------------------------------------- 인용 검증
def normalize(text: str) -> str:
    """공백·마크다운 장식을 정규화해 인용 대조에 쓴다."""
    t = re.sub(r"\s+", " ", text or "")
    return t.strip().lower()


def verify_quote(quote: str, doc_text: str) -> bool:
    """인용문이 원문에 (공백 정규화 후) 실제로 존재하는지 확인한다."""
    q = normalize(quote)
    if len(q) < 8:
        return False
    return q in normalize(doc_text)


# ---------------------------------------------------------------- 추출
# 강한 결정 표지 (점수 2) / 약한 표지 (점수 1)
STRONG_MARKERS = [
    r"결정(했|함|됨|이다|으로)", r"확정(됐|됨|했|함)", r"정해졌", r"정했다",
    r"채택", r"승인(했|함|됨)", r"하기로 (했|함|정)", r"(으로|로) 정(했|함|해)",
    r"전환(했|함|한다)", r"해고", r"위임(했|함|한다)", r"신설(했|함|됨)",
    r"모집(됐|됨|했)", r"완성(했|함|됨|됐다)", r"유지한다", r"따른다",
    r"\bdecided\b", r"\badopted\b", r"\bapproved\b",
]
WEAK_MARKERS = [r"결정", r"선택", r"규칙", r"원칙", r"확정", r"\bdecision\b"]
# 역할·직함 표현은 결정이 아님
EXCLUDE_PATTERNS = [r"결정권자", r"결정권", r"최종 결정$", r"결정 사항$"]


def split_sentences(text: str) -> list[tuple[int, str]]:
    """(줄번호, 문장) 목록. 마크다운 줄을 문장 단위로 쪼갠다."""
    out: list[tuple[int, str]] = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith(("#", "|", "```", "---")):
            continue
        line = re.sub(r"^[-*]\s+(\[[ x]\]\s+)?", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        # 문장 분리: 마침표/느낌표 뒤 공백 기준 (한국어 종결 포함)
        parts = re.split(r"(?<=[.!?。])\s+", line)
        for p in parts:
            p = p.strip()
            if len(p) >= 10:
                out.append((lineno, p))
    return out


def score_sentence(s: str) -> int:
    if any(re.search(p, s) for p in EXCLUDE_PATTERNS):
        return 0
    score = 0
    if any(re.search(p, s) for p in STRONG_MARKERS):
        score += 2
    if any(re.search(p, s, re.IGNORECASE) for p in WEAK_MARKERS):
        score += 1
    return score


def extract_candidates(doc_path: Path, min_score: int = 2) -> list[dict]:
    text = doc_path.read_text(encoding="utf-8")
    candidates, seen = [], set()
    for lineno, sentence in split_sentences(text):
        sc = score_sentence(sentence)
        if sc < min_score:
            continue
        key = normalize(sentence)
        if key in seen:
            continue
        seen.add(key)
        candidates.append({
            "quote": sentence,
            "source_path": str(doc_path),
            "line": lineno,
            "score": sc,
            "verified": verify_quote(sentence, text),
        })
    return candidates


# ---------------------------------------------------------------- 계보
def build_chains(decisions: list[dict]) -> tuple[list[list[dict]], list[str]]:
    """supersedes 링크를 따라 계보 체인(오래된→최신) 목록과 무결성 문제를 만든다."""
    by_id = {d["id"]: d for d in decisions}
    problems: list[str] = []
    children: dict[str, list[str]] = defaultdict(list)  # 옛 결정 -> 대체한 새 결정들
    for d in decisions:
        sup = d.get("supersedes")
        if sup:
            if sup not in by_id:
                problems.append(f"{d['id']}: supersedes 대상 없음({sup})")
            else:
                children[sup].append(d["id"])
                if by_id[sup].get("superseded_by") not in (None, d["id"]):
                    problems.append(
                        f"{sup}: superseded_by={by_id[sup].get('superseded_by')}인데 {d['id']}도 대체 주장")
    # 체인 루트 = supersedes가 없거나 대상이 없는 결정
    chains: list[list[dict]] = []
    visited: set[str] = set()

    def walk(start_id: str, chain: list[dict]) -> None:
        cur = start_id
        while cur and cur not in visited:
            visited.add(cur)
            chain.append(by_id[cur])
            nxt = children.get(cur, [])
            if len(nxt) > 1:
                problems.append(f"{cur}: {len(nxt)}개 결정이 대체함(분기) — {', '.join(nxt)}")
                # 첫 가지만 본 체인으로 잇고 나머지는 별도 체인으로 처리
                for extra in nxt[1:]:
                    sub: list[dict] = []
                    walk(extra, sub)
                    if sub:
                        chains.append(sub)
            cur = nxt[0] if nxt else None

    roots = [d["id"] for d in decisions if not d.get("supersedes") or d["supersedes"] not in by_id]
    for r in sorted(roots, key=lambda i: by_id[i].get("date", "")):
        chain: list[dict] = []
        walk(r, chain)
        if chain:
            chains.append(chain)
    leftovers = [d["id"] for d in decisions if d["id"] not in visited]
    for lid in leftovers:
        problems.append(f"{lid}: 계보 순환 또는 도달 불가(체인에 포함되지 않음)")
    chains.sort(key=lambda c: c[0].get("date", ""))
    return chains, problems


def render_report(store: dict, as_of: date) -> str:
    decisions = store["decisions"]
    chains, problems = build_chains(decisions)
    active = [d for d in decisions if d.get("status") == "active"]
    lines = [
        "# 결정 계보 리포트",
        "",
        f"- 기준일: {as_of.isoformat()} / 결정 총 {len(decisions)}건 (활성 {len(active)}, 대체됨 {len(decisions)-len(active)})",
        f"- 계보 체인: {len(chains)}개",
        "",
        "## 계보 트리",
        "",
    ]
    if not chains:
        lines.append("(결정 없음)")
    for ci, chain in enumerate(chains, 1):
        lines.append(f"### 체인 {ci} ({chain[0]['date']} → {chain[-1]['date']}, {len(chain)}단계)")
        lines.append("")
        for depth, d in enumerate(chain):
            indent = "  " * depth
            arrow = "└─ " if depth else ""
            vu = f", 유효 ~{d['valid_until']}" if d.get("valid_until") else ""
            lines.append(f"{indent}{arrow}**{d['title']}** (`{d['id']}`, {d['date']}, {d['status']}{vu})")
            lines.append(f"{indent}   - 채택: {d['chosen']}")
            if d.get("rejected_alternatives"):
                lines.append(f"{indent}   - 탈락: " + "; ".join(
                    f"{a['option']}({a['reason']})" for a in d["rejected_alternatives"]))
            if d.get("accepted_downsides"):
                lines.append(f"{indent}   - 수용한 단점: " + "; ".join(d["accepted_downsides"]))
            if d.get("revisit_conditions"):
                lines.append(f"{indent}   - 재검토: " + "; ".join(
                    (c.get("keyword") or c.get("description") or c["kind"]) for c in d["revisit_conditions"]))
            src = d.get("source") or {}
            if src.get("quote"):
                lines.append(f"{indent}   - 출처: `{src.get('path','')}` L{src.get('line','?')} "
                             f"인용검증={'통과' if src.get('verified') else '실패'}")
        lines.append("")
    if problems:
        lines += ["## 계보 무결성 문제", ""] + [f"- {p}" for p in problems] + [""]
    return "\n".join(lines)


# ---------------------------------------------------------------- 재검토
def revisit_reasons(d: dict, as_of: date, scan_texts: dict[str, str]) -> list[str]:
    """이 결정이 재투표 안건이 되는 사유 목록. 대체된 결정은 제외."""
    if d.get("status") == "superseded":
        return []
    reasons: list[str] = []
    vu = d.get("valid_until")
    if vu:
        try:
            if date.fromisoformat(str(vu)) < as_of:
                reasons.append(f"유효기간 만료 ({vu} < {as_of.isoformat()})")
        except ValueError:
            reasons.append(f"유효기간 형식 무효 ({vu}) — 재검토 필요")
    for cond in d.get("revisit_conditions", []):
        if cond.get("kind") == "keyword":
            kw = normalize(cond.get("keyword") or "")
            if not kw:
                continue
            for path, text in scan_texts.items():
                if kw in normalize(text):
                    reasons.append(f"재검토 키워드 '{cond['keyword']}' 감지 ({path})")
                    break
        elif cond.get("kind") == "date":
            cd = cond.get("description") or ""
            m = re.search(r"\d{4}-\d{2}-\d{2}", cd)
            if m and date.fromisoformat(m.group(0)) <= as_of:
                reasons.append(f"재검토 지정일 도달 ({m.group(0)})")
    return reasons


def render_revisit(store: dict, as_of: date, scan_texts: dict[str, str]) -> tuple[str, int]:
    agenda = []
    for d in store["decisions"]:
        rs = revisit_reasons(d, as_of, scan_texts)
        if rs:
            agenda.append((d, rs))
    lines = [
        "# 재투표 안건 목록",
        "",
        f"- 기준일: {as_of.isoformat()} / 안건 {len(agenda)}건",
        "",
    ]
    if not agenda:
        lines.append("재검토 조건을 충족한 결정이 없다.")
    for d, rs in agenda:
        lines.append(f"## {d['title']} (`{d['id']}`, {d['date']})")
        lines.append(f"- 현재 채택안: {d['chosen']}")
        lines.append(f"- 맥락: {d['context']}")
        for r in rs:
            lines.append(f"- 사유: {r}")
        if d.get("rejected_alternatives"):
            lines.append("- 과거 탈락 대안: " + "; ".join(
                f"{a['option']}({a['reason']})" for a in d["rejected_alternatives"]))
        lines.append("- 안건: 유지 / 수정 / 폐기 중 재투표")
        lines.append("")
    return "\n".join(lines), len(agenda)


# ---------------------------------------------------------------- CLI
def parse_rejected(values: list[str] | None) -> list[dict]:
    out = []
    for v in values or []:
        if "::" in v:
            opt, reason = v.split("::", 1)
        elif ":" in v:
            opt, reason = v.split(":", 1)
        else:
            opt, reason = v, ""
        out.append({"option": opt.strip(), "reason": reason.strip()})
    return out


def cmd_add(args) -> int:
    store = load_store(args.store)
    d = {
        "title": args.title.strip(), "context": args.context.strip(), "chosen": args.chosen.strip(),
        "date": args.date or date.today().isoformat(),
        "options_considered": args.option or [],
        "rejected_alternatives": parse_rejected(args.rejected),
        "accepted_downsides": args.downside or [],
        "valid_until": args.valid_until,
        "revisit_conditions": (
            [{"kind": "keyword", "keyword": k, "description": ""} for k in (args.revisit_keyword or [])]
            + ([{"kind": "manual", "keyword": "", "description": args.revisit_desc}] if args.revisit_desc else [])
        ),
        "supersedes": args.supersedes,
        "source": {"path": args.source or "", "quote": args.quote or "", "line": None, "verified": False},
        "tags": args.tag or [],
    }
    if args.id:
        d["id"] = args.id
    if d["source"]["quote"] and d["source"]["path"]:
        p = Path(d["source"]["path"])
        if p.is_file():
            d["source"]["verified"] = verify_quote(d["source"]["quote"], p.read_text(encoding="utf-8"))
    try:
        d = add_decision(store, d)
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    save_store(args.store, store)
    print(f"결정 등록: {d['id']} — {d['title']}")
    if d.get("supersedes"):
        print(f"계보 연결: {d['supersedes']} → {d['id']} (옛 결정 status=superseded)")
    if d["source"]["quote"]:
        print(f"인용 검증: {'통과' if d['source']['verified'] else '실패 (원문에서 인용을 찾지 못함)'}")
    return 0


def cmd_extract(args) -> int:
    all_cands: list[dict] = []
    for doc in args.doc:
        p = Path(doc)
        if not p.is_file():
            print(f"오류: 문서 없음: {p}", file=sys.stderr)
            return 2
        cands = extract_candidates(p, args.min_score)
        all_cands.extend(cands)
        print(f"{p}: 결정 후보 {len(cands)}건 (인용검증 통과 {sum(c['verified'] for c in cands)}건)")
        for c in cands:
            print(f"  L{c['line']} [점수 {c['score']}] {c['quote'][:100]}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(all_cands, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"후보 저장: {args.out}")
    if args.save:
        store = load_store(args.store)
        existing_quotes = {normalize((d.get("source") or {}).get("quote") or "") for d in store["decisions"]}
        saved = 0
        for c in all_cands:
            if not c["verified"] or normalize(c["quote"]) in existing_quotes:
                continue
            title = re.sub(r"\s+", " ", c["quote"])[:40]
            d = {
                "title": title, "context": f"문서 추출: {c['source_path']} L{c['line']}",
                "chosen": c["quote"], "date": args.date or date.today().isoformat(),
                "options_considered": [], "rejected_alternatives": [], "accepted_downsides": [],
                "valid_until": None, "revisit_conditions": [], "supersedes": None,
                "source": {"path": c["source_path"], "quote": c["quote"], "line": c["line"],
                           "verified": c["verified"]},
                "tags": ["extracted"],
            }
            try:
                add_decision(store, d)
                saved += 1
            except ValueError as e:
                print(f"  저장 건너뜀: {e}", file=sys.stderr)
        save_store(args.store, store)
        print(f"저장소에 신규 결정 {saved}건 등록 (중복·미검증 제외)")
    return 0


def cmd_verify(args) -> int:
    store = load_store(args.store)
    bad = 0
    cache: dict[str, str] = {}
    for d in store["decisions"]:
        src = d.get("source") or {}
        if not src.get("quote"):
            print(f"{d['id']}: 인용 없음 (건너뜀)")
            continue
        p = src.get("path") or ""
        if p not in cache:
            cache[p] = Path(p).read_text(encoding="utf-8") if p and Path(p).is_file() else ""
        ok = bool(cache[p]) and verify_quote(src["quote"], cache[p])
        src["verified"] = ok
        print(f"{d['id']}: 인용검증 {'통과' if ok else '실패'} — {src['quote'][:60]}")
        bad += 0 if ok else 1
    if args.update:
        save_store(args.store, store)
        print("검증 결과를 저장소에 반영했다.")
    print(f"판정: {'전부 통과' if bad == 0 else f'실패 {bad}건'}")
    return 0 if bad == 0 else 1


def cmd_link(args) -> int:
    store = load_store(args.store)
    by_id = {d["id"]: d for d in store["decisions"]}
    if args.new not in by_id or args.old not in by_id:
        print("오류: new/old 결정 ID가 저장소에 없음", file=sys.stderr)
        return 2
    new = by_id[args.new]
    new["supersedes"] = args.old
    errs = validate_decision(new, store)
    if errs:
        new["supersedes"] = None
        print(f"오류: {'; '.join(errs)}", file=sys.stderr)
        return 2
    old = by_id[args.old]
    old["status"] = "superseded"
    old["superseded_by"] = args.new
    save_store(args.store, store)
    print(f"계보 연결: {args.old} → {args.new}")
    return 0


def cmd_report(args) -> int:
    store = load_store(args.store)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    report = render_report(store, as_of)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"리포트: {args.out}")
    print(report)
    return 0


def cmd_revisit(args) -> int:
    store = load_store(args.store)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    scan_texts: dict[str, str] = {}
    for doc in args.scan or []:
        p = Path(doc)
        if not p.is_file():
            print(f"오류: 스캔 문서 없음: {p}", file=sys.stderr)
            return 2
        scan_texts[str(p)] = p.read_text(encoding="utf-8")
    report, n = render_revisit(store, as_of, scan_texts)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"안건 목록: {args.out}")
    print(report)
    return 0


def cmd_import_missions(args) -> int:
    """mission_record.py 대장의 decisions 필드를 결정 레코드로 가져온다."""
    ledger = Path(args.ledger)
    if not ledger.is_file():
        print(f"오류: 임무 대장 없음: {ledger}", file=sys.stderr)
        return 2
    store = load_store(args.store)
    existing = {(d.get("source") or {}).get("mission_id") for d in store["decisions"]}
    added = 0
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("id") in existing:
            continue
        for dec_text in row.get("decisions") or []:
            d = {
                "title": f"{row.get('title','임무')} — {dec_text[:30]}",
                "context": f"임무 기록에서 가져옴: {row.get('summary','')}",
                "chosen": dec_text,
                "date": row.get("date") or date.today().isoformat(),
                "options_considered": [], "rejected_alternatives": [], "accepted_downsides": [],
                "valid_until": None, "revisit_conditions": [], "supersedes": None,
                "source": {"path": str(ledger), "quote": dec_text, "line": None,
                           "verified": verify_quote(dec_text, ledger.read_text(encoding="utf-8")),
                           "mission_id": row.get("id")},
                "tags": ["mission-import"],
            }
            try:
                add_decision(store, d)
                added += 1
            except ValueError as e:
                print(f"  건너뜀: {e}", file=sys.stderr)
    save_store(args.store, store)
    print(f"임무 대장에서 결정 {added}건 가져왔다.")
    return 0


def cmd_list(args) -> int:
    store = load_store(args.store)
    print("| 날짜 | ID | 제목 | 상태 | 유효기간 | 대체 관계 |")
    print("|---|---|---|---|---|---|")
    for d in sorted(store["decisions"], key=lambda x: x.get("date", "")):
        rel = f"{d['supersedes']}→" if d.get("supersedes") else ""
        rel += f"→{d['superseded_by']}" if d.get("superseded_by") else ""
        print(f"| {d['date']} | {d['id']} | {d['title'][:40]} | {d['status']} | {d.get('valid_until') or '-'} | {rel} |")
    print(f"총 {len(store['decisions'])}건")
    return 0


def cmd_show(args) -> int:
    store = load_store(args.store)
    d = next((x for x in store["decisions"] if x["id"] == args.id), None)
    if not d:
        print(f"오류: 결정 없음: {args.id}", file=sys.stderr)
        return 2
    print(json.dumps(d, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="결정 계보 탐정")
    ap.add_argument("--store", type=Path, default=DEFAULT_STORE, help="결정 저장소 JSON")
    sub = ap.add_subparsers(dest="command", required=True)

    a = sub.add_parser("add", help="결정 수동 등록")
    a.add_argument("--id", default=None)
    a.add_argument("--title", required=True)
    a.add_argument("--context", required=True, help="맥락")
    a.add_argument("--chosen", required=True, help="채택한 선택지")
    a.add_argument("--date", default=None, help="YYYY-MM-DD (기본 오늘)")
    a.add_argument("--option", action="append", help="검토한 선택지 (반복 가능)")
    a.add_argument("--rejected", action="append", help="탈락 대안 '옵션::이유' (반복 가능)")
    a.add_argument("--downside", action="append", help="수용한 단점 (반복 가능)")
    a.add_argument("--valid-until", default=None, help="유효기간 YYYY-MM-DD")
    a.add_argument("--revisit-keyword", action="append", help="재검토 키워드 조건 (반복 가능)")
    a.add_argument("--revisit-desc", default=None, help="재검토 조건 설명(수동)")
    a.add_argument("--supersedes", default=None, help="대체하는 옛 결정 ID")
    a.add_argument("--source", default=None, help="출처 문서 경로")
    a.add_argument("--quote", default=None, help="원문 인용")
    a.add_argument("--tag", action="append")
    a.set_defaults(func=cmd_add)

    e = sub.add_parser("extract", help="문서에서 결정 후보 추출")
    e.add_argument("--doc", action="append", required=True, help="마크다운 문서 (반복 가능)")
    e.add_argument("--min-score", type=int, default=2)
    e.add_argument("--out", type=Path, default=BASE / "output" / "extracted_candidates.json")
    e.add_argument("--save", action="store_true", help="검증 통과 후보를 저장소에 등록")
    e.add_argument("--date", default=None, help="등록 시 결정일 (기본 오늘)")
    e.set_defaults(func=cmd_extract)

    v = sub.add_parser("verify", help="인용 원문 대조 재검증")
    v.add_argument("--update", action="store_true", help="검증 결과를 저장소에 반영")
    v.set_defaults(func=cmd_verify)

    li = sub.add_parser("link", help="superseded 링크 연결")
    li.add_argument("--new", required=True)
    li.add_argument("--old", required=True)
    li.set_defaults(func=cmd_link)

    r = sub.add_parser("report", help="계보 리포트")
    r.add_argument("--as-of", default=None)
    r.add_argument("--out", type=Path, default=BASE / "output" / "lineage_report.md")
    r.set_defaults(func=cmd_report)

    rv = sub.add_parser("revisit", help="재투표 안건 목록")
    rv.add_argument("--as-of", default=None)
    rv.add_argument("--scan", action="append", help="재검토 키워드를 찾을 문서 (반복 가능)")
    rv.add_argument("--out", type=Path, default=BASE / "output" / "revisit_agenda.md")
    rv.set_defaults(func=cmd_revisit)

    im = sub.add_parser("import-missions", help="임무 대장 decisions 가져오기")
    im.add_argument("--ledger", type=Path, default=DEFAULT_MISSION_LEDGER)
    im.set_defaults(func=cmd_import_missions)

    ls = sub.add_parser("list", help="결정 목록")
    ls.set_defaults(func=cmd_list)

    sh = sub.add_parser("show", help="결정 상세")
    sh.add_argument("id")
    sh.set_defaults(func=cmd_show)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as ex:
        print(f"오류: {ex}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
