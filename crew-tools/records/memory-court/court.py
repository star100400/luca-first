#!/usr/bin/env python3
"""기억 충돌 재판소 (Memory Court) — 루루 크루 기록·문서부 특화 기능.

MEMORY.md와 기록 파일들에서 고위험 속성(날짜·수치·상태·식별자) 주장을
속성-값 형태로 추출하고, 같은 속성에 서로 다른 값이 기록된 충돌 쌍을 탐지해
사건 파일(양쪽 증거·원문 인용)을 만든다. 판결(채택 값·근거·행동 변화)을
판례로 저장해 같은 충돌 재발 시 재사용하고, "왜 바뀌었고 행동이 어떻게
달라지는가"를 담은 changelog를 생성한다.

오탐 방지를 위해 추출은 좁은 패턴 등록부(EXTRACTORS)로만 수행한다.
과거 서술("처음에 X였으나 Y로 다시 연결")은 historical로 표시해 충돌
대상에서 제외하고, 표기 차이(날짜 형식·띄어쓰기·상태 동의어·범위 표기)는
정규화해 동일 값으로 본다.

기존 도구 연동: ../consistency_checker.py의 parse_roster를 재사용해
roster 명단에서 부서별 실제 인원을 파생 주장으로 만든다(표기 인원과 대조).

종료 코드: 0=정상(미결 충돌 없음/명령 성공), 1=판례 없는 충돌 존재,
2=실행 오류(입력 없음·깨진 데이터·잘못된 판결 입력 등).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
DEFAULT_FILES = [
    HOME / "MEMORY.md",
    HOME / "workspace/party/roster.md",
    HOME / "workspace/party/elite-agents.md",
]
DEFAULT_DATA_DIR = HERE / "data"
DEFAULT_CASES_DIR = HERE / "cases"
DEFAULT_OUTPUT_DIR = HERE / "output"

# ---------------------------------------------------------------------------
# 속성 등록부: 속성 접두사 -> (종류, 심각도, 한국어 라벨)
# ---------------------------------------------------------------------------
ATTR_META: list[tuple[str, str, str, str]] = [
    ("crew.", "number", "중간", "크루 인원"),
    ("dept.", "mixed", "중간", "부서"),
    ("ops.", "range", "중간", "운영 수치"),
    ("rules.", "number", "중간", "운영 규칙"),
    ("elite.", "mixed", "중간", "정예 요원"),
    ("feature.", "status", "높음", "특화 기능 상태"),
    ("service.", "status", "높음", "서비스 연결 상태"),
    ("account.", "identifier", "높음", "계정 식별자"),
    ("notion_page.", "identifier", "높음", "Notion 페이지 식별자"),
    ("role.", "identifier", "높음", "역할 담당자"),
    ("species.", "identifier", "중간", "부서 종족"),
    ("party.", "identifier", "높음", "파티"),
    ("assistant.", "identifier", "높음", "어시스턴트"),
    ("event.", "date", "높음", "사건 날짜"),
    ("recruit.", "date", "높음", "모집 날짜"),
]
SEVERITY_ORDER = {"높음": 0, "중간": 1, "낮음": 2}

DEPTS = ["정보탐색부", "코드 작성부", "디자인·영상부", "기록·문서부", "음악·콘텐츠부", "운영·지원부"]
SPECIES = ["인간", "수인족", "엘프족", "현자족", "정령족", "드워프족"]
FEATURES = {
    "반증 헌터": "hunter",
    "캐릭터 동일성 잠금": "identity_lock",
    "기억 충돌 재판소": "memory_court",
}
SERVICES = [
    "Gmail", "Google Drive", "Google Calendar", "Google Docs", "Google Sheets",
    "Google Slides", "Google Forms", "Google Tasks", "Google 연락처",
    "Canva", "Spotify", "Todoist", "Zoom", "Notion", "Shop Pay",
    "Dropbox", "Expedia", "MyRealTrip", "Klook", "GitHub",
]

EMAIL_RE = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
DEPT_RE = "(" + "|".join(DEPTS) + ")"


def _load_persons() -> set[str]:
    """인물 이름 등록부: consistency_checker.NAME_SLUGS + 정예 요원·헌터.

    역할·부서장 추출에서 '검수는 부대장 루카가 한다' 같은 비인물 주어를
    걸러내는 오탐 방지 장치다.
    """
    persons = {"루안", "루카", "리오", "렌", "카이", "타오", "미아", "노아", "소이",
               "카엘", "세라", "바인"}
    path = HERE.parent / "consistency_checker.py"
    if path.exists():
        try:
            spec = importlib.util.spec_from_file_location("consistency_checker_persons", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            persons |= set(getattr(mod, "NAME_SLUGS", {}).keys())
        except Exception:
            pass
    return persons


PERSONS = _load_persons()
_JOSA = ("으로", "입니다", "이다", "로", "이", "가", "은", "는", "을", "를", "와", "과", "도", "의")


def normalize_person(raw: str) -> str:
    """조사 붙은 이름('루카로', '가온이')을 인물 등록부 기준으로 정규화한다.

    등록부에 있는 이름('미로'처럼 조사처럼 끝나는 이름 포함)은 그대로 둔다.
    """
    if raw in PERSONS:
        return raw
    for suf in _JOSA:
        if raw.endswith(suf) and raw[: -len(suf)] in PERSONS:
            return raw[: -len(suf)]
    return raw
DATE_PATTERNS = [
    (re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})"), "iso"),
    (re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,2})"), "dot"),
    (re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})"), "slash"),
    (re.compile(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일"), "korean"),
]
DATE_ANY = r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{4}\.\d{1,2}\.\d{1,2}|\d{4}/\d{1,2}/\d{1,2}|\d{4}년\s*\d{1,2}월\s*\d{1,2}일)"


def attr_meta(attribute: str) -> tuple[str, str, str]:
    for prefix, kind, severity, label in ATTR_META:
        if attribute.startswith(prefix):
            return kind, severity, label
    return "text", "중간", attribute


# ---------------------------------------------------------------------------
# 정규화
# ---------------------------------------------------------------------------
_FULLWIDTH = str.maketrans("０１２３４５６７８９", "0123456789")


def norm_number(raw: str) -> str:
    s = raw.translate(_FULLWIDTH).replace(",", "").replace(" ", "").strip()
    return str(int(s)) if s.isdigit() else s


def parse_date_token(token: str) -> tuple[str, bool, str]:
    """날짜 토큰 -> (정규화 값, 유효 여부, 무효 사유)."""
    token = token.strip()
    for pat, _ in DATE_PATTERNS:
        m = pat.fullmatch(token)
        if m:
            y, mo, d = (int(g) for g in m.groups())
            try:
                return date(y, mo, d).isoformat(), True, ""
            except ValueError as e:
                return token, False, f"존재하지 않는 날짜: {e}"
    return token, False, "날짜 형식으로 해석 불가"


def norm_range(a: str, b: str) -> tuple[str, bool, str]:
    ia, ib = int(norm_number(a)), int(norm_number(b))
    if ia > ib:
        return f"{ia}-{ib}", False, f"범위 역전({ia} > {ib})"
    return f"{ia}-{ib}", True, ""


FEATURE_STATUS = [
    (re.compile(r"완성|완료|제작\s*완료|개발\s*완료"), "completed"),
    (re.compile(r"진행\s*중|개발\s*중|제작\s*중"), "in_progress"),
    (re.compile(r"계획\s*단계|계획서"), "planned"),
]
# 서비스 상태 구(phrase): (정규식, 정규화 값, 우선순위) — pending이 같은 줄의 not_connected를 이긴다
SERVICE_PHRASES = [
    (re.compile(r"연결\s*승인[^.]*?기다리는\s*중|연결\s*승인\s*대기"), "pending", 3),
    (re.compile(r"연결하지\s*않기로|연결\s*패스|연결\s*거부"), "declined", 2),
    (re.compile(r"연기됐다|연기하기로|나중에\s*다시\s*시도"), "deferred", 2),
    (re.compile(r"연결되어\s*있다|연결돼\s*있다|연결\s*완료|연결됐다|다시\s*연결했다|연결돼\s*있었"), "connected", 1),
    (re.compile(r"연결되지\s*않았다|연결\s*안\s*됨|미연결|아직\s*연결되지\s*않"), "not_connected", 1),
    (re.compile(r"연결을?\s*해제|연결\s*해제"), "not_connected", 1),
]
HISTORICAL_MARKERS = ("처음에", "과거", "이전에는", "었으나", "였으나", "해제한 뒤", "해제하고", "다시 연결")


def norm_name_set(names: list[str]) -> str:
    return ",".join(sorted({n.strip() for n in names if n.strip()}))


# ---------------------------------------------------------------------------
# 주장(claim)
# ---------------------------------------------------------------------------
@dataclass
class Claim:
    attribute: str
    value: str            # 정규화 값
    raw: str              # 원문 표기
    source: str           # 파일 경로(표시용)
    line: int             # 1-based 행 번호 (0=파생 주장)
    quote: str            # 원문 인용 (해당 줄)
    extractor: str        # 추출 패턴 id
    temporal: str = "current"   # current | historical
    valid: bool = True
    invalid_reason: str = ""

    def key(self) -> tuple:
        return (self.attribute, self.value, self.source, self.line, self.extractor, self.temporal)


class ClaimSink:
    def __init__(self) -> None:
        self.claims: list[Claim] = []
        self._seen: set[tuple] = set()

    def add(self, claim: Claim) -> None:
        k = claim.key()
        if k in self._seen:
            return
        self._seen.add(k)
        self.claims.append(claim)


def _date_claim(sink, attribute, token, source, lineno, quote, extractor):
    value, ok, reason = parse_date_token(token)
    sink.add(Claim(attribute, value, token, source, lineno, quote, extractor,
                   valid=ok, invalid_reason=reason))


# ---------------------------------------------------------------------------
# 줄 단위 추출기들 (좁은 패턴 등록부)
# ---------------------------------------------------------------------------
def ex_crew_counts(line, source, lineno, sink):
    q = line.strip()
    m = re.search(r"크루\s*총원\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.grand_total", norm_number(m.group(1)), m.group(0), source, lineno, q, "grand_total"))
    m = re.search(r"전\s*인원\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.base_total", norm_number(m.group(1)), m.group(0), source, lineno, q, "base_total_jeon"))
    m = re.search(r"(\d+)\s*명\s*전체\s*단체샷", line)
    if m:
        sink.add(Claim("crew.base_total", norm_number(m.group(1)), m.group(0), source, lineno, q, "base_total_photo"))
    m = re.search(r"크루\s*(\d+)\s*명\s*전원(?:을)?\s*해고", line)
    if m:
        sink.add(Claim("crew.dismissed_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "dismissed"))
    m = re.search(r"(\d+)\s*개\s*부서\s*[×xX]\s*(\d+)\s*명\s*=\s*크루\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.dept_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "dept_formula"))
        sink.add(Claim("crew.per_dept_count", norm_number(m.group(2)), m.group(0), source, lineno, q, "dept_formula"))
        sink.add(Claim("crew.total_excluding_command", norm_number(m.group(3)), m.group(0), source, lineno, q, "dept_formula"))
    else:
        # 부서 수 주장은 구성·총량 맥락에서만 받는다 ("5개 부서 동시 병렬" 같은 부분 언급 제외)
        m = re.search(r"(\d+)\s*개\s*부서\s*\d+\s*명\s*구성", line) or re.search(r"크루\s*(\d+)\s*개\s*부서", line)
        if m:
            sink.add(Claim("crew.dept_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "dept_count"))
        m = re.search(r"총\s*(\d+)\s*명의\s*크루", line)
        if m:
            sink.add(Claim("crew.total_excluding_command", norm_number(m.group(1)), m.group(0), source, lineno, q, "total_excl"))
        m = re.search(r"크루\s*(\d+)\s*명\s*\(루안", line)
        if m:
            sink.add(Claim("crew.total_excluding_command", norm_number(m.group(1)), m.group(0), source, lineno, q, "total_excl_paren"))
    m = re.search(r"부서마다\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.per_dept_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "per_dept"))
    m = re.search(r"이미지\s*파일은.{0,100}?(\d+)\s*장", line)
    if m:
        sink.add(Claim("crew.sheet_image_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "sheet_images"))
    m = re.search(r"정예\s*요원\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("elite.count", norm_number(m.group(1)), m.group(0), source, lineno, q, "elite_count"))
    m = re.search(r"정예\s*요원\s*\d+\s*명\(([^)]+)\)", line)
    if m:
        names = [part.strip().split()[0] for part in m.group(1).split("·") if part.strip()]
        if names:
            sink.add(Claim("elite.members", norm_name_set(names), m.group(0), source, lineno, q, "elite_members_list"))
    m = re.search(r"헌터\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.hunter_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "hunter_count"))
    m = re.search(r"헌터\s*\d+\s*명\(([^)]+)\)", line)
    if m:
        names = [part.strip().split()[0] for part in m.group(1).split("·") if part.strip()]
        if names:
            sink.add(Claim("crew.hunter_members", norm_name_set(names), m.group(0), source, lineno, q, "hunter_members_list"))
    m = re.search(r"동시\s*가동\s*최적\s*구간[^\d]*(\d+)\s*[~\-–]\s*(\d+)\s*명", line)
    if m:
        v, ok, reason = norm_range(m.group(1), m.group(2))
        sink.add(Claim("ops.concurrent_range", v, m.group(0), source, lineno, q, "concurrent_range",
                       valid=ok, invalid_reason=reason))
    m = re.search(r"동시\s*가동은\s*(\d+)\s*[~\-–]\s*(\d+)\s*명", line)
    if m:
        v, ok, reason = norm_range(m.group(1), m.group(2))
        sink.add(Claim("ops.elite_concurrent_range", v, m.group(0), source, lineno, q, "elite_concurrent_range",
                       valid=ok, invalid_reason=reason))
    m = re.search(r"운영\s*규칙\s*(\d+)\s*개", line)
    if m:
        sink.add(Claim("rules.count", norm_number(m.group(1)), m.group(0), source, lineno, q, "rules_stated"))
    m = re.search(r"특화\s*기능\s*(\d+)\s*종의\s*개발\s*계획", line)
    if m:
        sink.add(Claim("feature.planned_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "feature_planned"))
    else:
        m = re.search(r"특화\s*기능\s*(\d+)\s*종", line)
        if m:
            sink.add(Claim("feature.special_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "feature_count"))


def ex_dept_headings(line, source, lineno, sink):
    q = line.strip()
    m = re.match(r"^###\s+(.+?부)\s*\((\d+)\s*명", line)
    if m and m.group(1).strip() in DEPTS:
        sink.add(Claim(f"dept.{m.group(1).strip()}.member_count", norm_number(m.group(2)),
                       m.group(0), source, lineno, q, "dept_stated_count"))
    m = re.match(r"^###\s+반증\s*헌터대\s*\((\d+)\s*명", line)
    if m:
        sink.add(Claim("crew.hunter_count", norm_number(m.group(1)), m.group(0), source, lineno, q, "hunter_heading_count"))
    m = re.match(r"^##\s+요원\s*(\d+)\s*명", line)
    if m:
        sink.add(Claim("elite.count", norm_number(m.group(1)), m.group(0), source, lineno, q, "elite_heading_count"))


def ex_dept_leaders(line, source, lineno, sink):
    q = line.strip()

    def _leader(dept, raw_name, extractor):
        name = normalize_person(raw_name)
        if name in PERSONS:
            sink.add(Claim(f"dept.{dept}.leader", name, f"{dept} {raw_name}", source, lineno, q, extractor))

    m = re.search(r"부서장은\s*([^.]+?)(?:다\.|다$|\.)", line)
    if m:
        for dept, name in re.findall(DEPT_RE + r"\s+([가-힣]+)", m.group(1)):
            _leader(dept, name, "leader_list")
    for dept, name in re.findall(DEPT_RE + r"\s*—\s*부서장\s+([가-힣]+)", line):
        _leader(dept, name, "leader_dash")
    for dept, name in re.findall(DEPT_RE + r"장\s+([가-힣]+)", line):
        _leader(dept, name, "leader_title")


def ex_species(line, source, lineno, sink):
    q = line.strip()
    for dept, sp in re.findall(DEPT_RE + r"\s*[:：]?\s+?(인간|수인족|엘프족|현자족|정령족|드워프족)", line):
        sink.add(Claim(f"species.{dept}", sp, f"{dept} {sp}", source, lineno, q, "species_assign"))


def ex_accounts(line, source, lineno, sink):
    q = line.strip()
    m = re.search(rf"주\s*Google\s*계정[은는]?\s*({EMAIL_RE})", line)
    if m:
        sink.add(Claim("account.primary_email", m.group(1).lower(), m.group(1), source, lineno, q, "primary_email"))
    m = re.search(rf"남의\s*계정\(\s*({EMAIL_RE})\s*\)", line)
    if m:
        sink.add(Claim("account.notion_email", m.group(1).lower(), m.group(1), source, lineno, q,
                       "notion_email_historical", temporal="historical"))
    m = re.search(rf"처음에[^.]*?\(\s*({EMAIL_RE})\s*\)", line)
    if m and not re.search(r"남의\s*계정", line):
        sink.add(Claim("account.notion_email", m.group(1).lower(), m.group(1), source, lineno, q,
                       "notion_email_historical", temporal="historical"))
    m = re.search(rf"루안의\s*계정\s+({EMAIL_RE})", line)
    if m:
        sink.add(Claim("account.notion_email", m.group(1).lower(), m.group(1), source, lineno, q, "notion_email_current"))
    m = re.search(rf"계정\s+({EMAIL_RE})\(사용자명", line)
    if m:
        sink.add(Claim("account.notion_email", m.group(1).lower(), m.group(1), source, lineno, q, "notion_email_username"))
    m = re.search(rf"Notion[^.]*?계정\s+({EMAIL_RE})", line)
    if m and "처음에" not in line:
        sink.add(Claim("account.notion_email", m.group(1).lower(), m.group(1), source, lineno, q, "notion_email_line"))


def ex_identity(line, source, lineno, sink):
    q = line.strip()
    m = re.search(r"어시스턴트\s*이름은\s*([가-힣A-Za-z]+)", line)
    if m:
        sink.add(Claim("assistant.name", normalize_person(m.group(1)), m.group(0), source, lineno, q, "assistant_name"))
    m = re.search(r"파티\s*이름은\s*[\"“]([^\"”]+)[\"”]", line)
    if m:
        sink.add(Claim("party.name", m.group(1).strip(), m.group(0), source, lineno, q, "party_name"))
    m = re.search(r"파티\s*이름\s*[\"“]([^\"”]+)[\"”]\s*확정", line)
    if m:
        sink.add(Claim("party.name", m.group(1).strip(), m.group(0), source, lineno, q, "party_name_confirmed"))
    m = re.match(r"^###\s+([가-힣]+)\s+—\s*(파티장|부대장)", line)
    if m and normalize_person(m.group(1)) in PERSONS:
        sink.add(Claim(f"role.{m.group(2)}", normalize_person(m.group(1)), m.group(0), source, lineno, q, "role_heading"))
    m = re.search(r"([가-힣]+)은\s*파티장", line)
    if m and normalize_person(m.group(1)) in PERSONS:
        sink.add(Claim("role.파티장", normalize_person(m.group(1)), m.group(0), source, lineno, q, "role_party_leader"))
    m = re.search(r"([가-힣]+)는\s*부대장", line)
    if m and normalize_person(m.group(1)) in PERSONS:
        sink.add(Claim("role.부대장", normalize_person(m.group(1)), m.group(0), source, lineno, q, "role_vice_leader"))
    m = re.search(r"[\"“]([^\"”]{2,40})[\"”]\s*페이지\(id\s*`?([0-9a-fA-F-]{36})`?\)", line)
    if m:
        sink.add(Claim(f"notion_page.{m.group(1).strip()}.id", m.group(2).lower(), m.group(2),
                       source, lineno, q, "notion_page_id_titled"))
    m = re.search(r"Notion\s*페이지\s*id\s*`?([0-9a-fA-F-]{36})`?", line)
    if m and "헌터" in line:
        sink.add(Claim("notion_page.반증 헌터대.id", m.group(1).lower(), m.group(1),
                       source, lineno, q, "notion_page_id_hunter"))


def ex_feature_status(line, source, lineno, sink):
    q = line.strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.。])\s+", line) if s.strip()]
    # "특화 기능 N종이 ... 완성됐다" 문장은 같은 줄에서 이름이 언급된 기능들에 상태를 적용한다
    line_features = [alias for alias in FEATURES if alias in line]
    for sent in sentences:
        sent_features = [alias for alias in FEATURES if alias in sent]
        status = None
        raw_status = ""
        for pat, val in FEATURE_STATUS:
            sm = pat.search(sent)
            if sm:
                status, raw_status = val, sm.group(0)
                break
        if status is None:
            continue
        targets = sent_features
        if not targets and re.search(r"특화\s*기능\s*\d+\s*종", sent):
            targets = line_features
        for alias in targets:
            sink.add(Claim(f"feature.{FEATURES[alias]}.status", status, raw_status,
                           source, lineno, q, "feature_status_sentence"))


def ex_service_status(line, source, lineno, sink):
    q = line.strip()
    present = [s for s in SERVICES if s in line]
    if not present:
        return
    hits = []  # (위치, 값, 우선순위, 원문)
    for pat, val, prio in SERVICE_PHRASES:
        for m in pat.finditer(line):
            hits.append((m.start(), val, prio, m.group(0)))
    if not hits:
        return
    hits.sort()
    # pending(연결 승인 대기)은 같은 줄의 not_connected를 이긴다
    pending = [h for h in hits if h[1] == "pending"]
    if pending:
        current_val, current_raw = "pending", pending[0][3]
        historical = [h for h in hits if h[1] != "pending"]
    else:
        # 과거 서술이 섞인 줄에서는 마지막 상태 구가 현재 상태다
        current_val, current_raw = hits[-1][1], hits[-1][3]
        historical = hits[:-1] if any(mk in line for mk in HISTORICAL_MARKERS) else []
        if not historical and len({h[1] for h in hits}) > 1:
            # 과거 표지 없이 서로 다른 상태가 한 줄에 있으면 전부 현재 주장으로 남긴다(충돌로 탐지)
            historical = []
            for _, val, _, raw in hits:
                for svc in present:
                    sink.add(Claim(f"service.{svc}.status", val, raw, source, lineno, q, "service_status_line"))
            return
    for svc in present:
        sink.add(Claim(f"service.{svc}.status", current_val, current_raw, source, lineno, q, "service_status_line"))
        for _, val, _, raw in historical:
            if val != current_val:
                sink.add(Claim(f"service.{svc}.status", val, raw, source, lineno, q,
                               "service_status_historical", temporal="historical"))


def ex_event_dates(line, source, lineno, sink):
    q = line.strip()
    m = re.search(rf"체제\s*전환\s*\(?\s*({DATE_ANY})\s*\)?", line)
    if m:
        _date_claim(sink, "event.regime_change.date", m.group(1), source, lineno, q, "regime_change_date")
    m = re.match(rf"^-\s*({DATE_ANY})\s*[:：][^.]*해고", line)
    if m:
        _date_claim(sink, "event.regime_change.date", m.group(1), source, lineno, q, "regime_change_log_date")
    m = re.search(rf"헌터대\s*\(\d+명,\s*({DATE_ANY})\s*신설\)", line)
    if m:
        _date_claim(sink, "event.hunter_founded.date", m.group(1), source, lineno, q, "hunter_founded_heading")
    m = re.search(rf"({DATE_ANY})에\s*신설", line)
    if m and "헌터" in line:
        _date_claim(sink, "event.hunter_founded.date", m.group(1), source, lineno, q, "hunter_founded_sentence")
    m = re.search(rf"구성이\s*({DATE_ANY})에\s*확정", line)
    if m:
        _date_claim(sink, "event.crew_formed.date", m.group(1), source, lineno, q, "crew_formed_date")
    # 모집 날짜: "테오(탐색·수집), 가온(정밀 검사·보고서)이 2026-12-16에 모집됐다"
    def _recruit(name, token, extractor):
        name = normalize_person(name)
        if name in PERSONS:
            _date_claim(sink, f"recruit.{name}.date", token, source, lineno, q, extractor)

    m = re.search(rf"([가-힣]+)\([^)]*\),\s*([가-힣]+)\([^)]*\)[이가]\s*({DATE_ANY})에\s*모집", line)
    if m:
        _recruit(m.group(1), m.group(3), "recruit_pair")
        _recruit(m.group(2), m.group(3), "recruit_pair")
    else:
        m = re.search(rf"([가-힣]+)\([^)]*\)[이가]\s*({DATE_ANY})에\s*모집", line)
        if m:
            _recruit(m.group(1), m.group(2), "recruit_single")
    m = re.match(rf"^###\s+([가-힣]+)\s+—[^(\n]*\(\s*({DATE_ANY})\s*모집\)", line)
    if m:
        _recruit(m.group(1), m.group(2), "recruit_heading")
    m = re.match(rf"^-\s*({DATE_ANY})\s*[:：][^.]*?([가-힣]+)\([^)]*\),\s*([가-힣]+)\([^)]*\)\s*모집", line)
    if m:
        _recruit(m.group(2), m.group(1), "recruit_log")
        _recruit(m.group(3), m.group(1), "recruit_log")


LINE_EXTRACTORS = [
    ex_crew_counts, ex_dept_headings, ex_dept_leaders, ex_species,
    ex_accounts, ex_identity, ex_feature_status, ex_service_status, ex_event_dates,
]


# ---------------------------------------------------------------------------
# 다중 줄 파생 추출 (기존 consistency_checker 연동 포함)
# ---------------------------------------------------------------------------
def _load_consistency_checker():
    path = HERE.parent / "consistency_checker.py"
    if not path.exists():
        return None
    try:
        spec = importlib.util.spec_from_file_location("consistency_checker", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def extract_derived(lines: list[str], source: str, sink: ClaimSink, checker_mod) -> None:
    text = "\n".join(lines)
    # 1) roster 명단 파생: consistency_checker.parse_roster 재사용
    dept_heading_found = any(re.match(r"^###\s+.+?부\s*\(10명", ln) for ln in lines)
    if dept_heading_found and checker_mod is not None:
        try:
            depts = checker_mod.parse_roster(Path(source)) if Path(source).exists() else {}
        except Exception:
            depts = {}
        if depts:
            base_total = 0
            for dept, members in depts.items():
                base_total += len(members)
                if dept in DEPTS:
                    sink.add(Claim(f"dept.{dept}.member_count", str(len(members)),
                                   f"명단 {len(members)}명", source, 0,
                                   f"(파생) consistency_checker.parse_roster: {dept} 명단 {len(members)}명 — {', '.join(members)}",
                                   "roster_listed_count"))
            # 총합 파생 주장은 6개 부서 명단이 모두 있는 완전한 roster에서만 낸다
            # (부분 명단 파일의 합계를 전체 총원으로 오인하는 오탐 방지)
            complete_roster = all(depts.get(d) for d in DEPTS)
            if complete_roster:
                sink.add(Claim("crew.base_total", str(base_total), f"명단 합계 {base_total}명", source, 0,
                               f"(파생) consistency_checker.parse_roster: 지휘부+6개 부서 명단 합계 {base_total}명",
                               "roster_base_total"))
            # 헌터 명단 파생 + 총원 파생
            hunter_members = _listed_members_under(lines, r"^###\s+반증\s*헌터대")
            if hunter_members:
                sink.add(Claim("crew.hunter_count", str(len(hunter_members)),
                               f"명단 {len(hunter_members)}명", source, 0,
                               f"(파생) 반증 헌터대 명단 {len(hunter_members)}명 — {', '.join(hunter_members)}",
                               "hunter_listed_count"))
                sink.add(Claim("crew.hunter_members", norm_name_set(hunter_members),
                               ", ".join(hunter_members), source, 0,
                               f"(파생) 반증 헌터대 명단 — {', '.join(hunter_members)}",
                               "hunter_listed_members"))
                if complete_roster:
                    sink.add(Claim("crew.grand_total", str(base_total + len(hunter_members)),
                                   f"파생 합계 {base_total + len(hunter_members)}명", source, 0,
                                   f"(파생) 기본 명단 {base_total}명 + 헌터 {len(hunter_members)}명 = {base_total + len(hunter_members)}명",
                                   "roster_grand_total"))
    # 2) 부서장 파생: 부서 섹션 안의 "- 이름 — 부서장" 줄
    current_dept = None
    for idx, line in enumerate(lines, start=1):
        m = re.match(r"^###\s+(.+?부)\s*\(", line)
        if m and m.group(1).strip() in DEPTS:
            current_dept = m.group(1).strip()
            continue
        if line.startswith("## ") or (line.startswith("### ") and not m):
            current_dept = None
        if current_dept:
            m2 = re.match(r"^-\s+([가-힣]+)\s+—\s*부서장", line)
            if m2:
                sink.add(Claim(f"dept.{current_dept}.leader", m2.group(1), m2.group(0),
                               source, idx, line.strip(), "leader_section"))
    # 3) 운영 규칙 개수 파생: "운영 규칙" 제목 아래 번호 목록 개수
    for heading_pat, attr, extractor in [
        (r"^##\s+운영\s*규칙", "rules.count", "rules_listed_count"),
        (r"^##\s+운용\s*규칙", "elite.rules_count", "elite_rules_listed_count"),
    ]:
        count = _count_numbered_under(lines, heading_pat)
        if count is not None:
            sink.add(Claim(attr, str(count), f"번호 목록 {count}개", source, 0,
                           f"(파생) 규칙 섹션 번호 목록 {count}개", extractor))
    # 4) 정예 요원 명단 파생: "### 이름 — ...요원" 제목들
    elite_names = []
    for line in lines:
        m = re.match(r"^###\s+([가-힣]+)\s+—\s+.*요원", line)
        if m:
            elite_names.append(m.group(1))
    if elite_names:
        sink.add(Claim("elite.members", norm_name_set(elite_names), ", ".join(elite_names),
                       source, 0, f"(파생) 요원 제목 명단 — {', '.join(elite_names)}", "elite_heading_members"))
        sink.add(Claim("elite.count", str(len(elite_names)), f"제목 {len(elite_names)}개",
                       source, 0, f"(파생) 요원 제목 {len(elite_names)}개", "elite_heading_count_derived"))


def _listed_members_under(lines: list[str], heading_pat: str) -> list[str]:
    members: list[str] = []
    inside = False
    for line in lines:
        if re.match(heading_pat, line):
            inside = True
            continue
        if inside and (line.startswith("## ") or line.startswith("### ")):
            break
        if inside:
            m = re.match(r"^-\s+([가-힣]+)\s+—", line)
            if m:
                members.append(m.group(1))
    return members


def _count_numbered_under(lines: list[str], heading_pat: str) -> int | None:
    inside = False
    count = 0
    found = False
    for line in lines:
        if re.match(heading_pat, line):
            inside = True
            found = True
            continue
        if inside and line.startswith("## "):
            break
        if inside and re.match(r"^\d+\.\s", line):
            count += 1
    return count if found else None


def extract_claims(paths: list[Path]) -> list[Claim]:
    sink = ClaimSink()
    checker_mod = _load_consistency_checker()
    for path in paths:
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        source = str(path)
        for idx, line in enumerate(lines, start=1):
            for extractor in LINE_EXTRACTORS:
                extractor(line, source, idx, sink)
        extract_derived(lines, source, sink, checker_mod)
    return sink.claims


# ---------------------------------------------------------------------------
# 충돌 탐지
# ---------------------------------------------------------------------------
def fingerprint(attribute: str, values: list[str]) -> str:
    raw = attribute + "|" + "|".join(sorted(values))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def detect_conflicts(claims: list[Claim]) -> list[dict]:
    by_attr: dict[str, list[Claim]] = {}
    for c in claims:
        if c.temporal != "current":
            continue
        by_attr.setdefault(c.attribute, []).append(c)
    conflicts: list[dict] = []
    for attribute in sorted(by_attr):
        group = by_attr[attribute]
        valid_claims = [c for c in group if c.valid]
        invalid_claims = [c for c in group if not c.valid]
        values = sorted({c.value for c in valid_claims})
        kind, severity, label = attr_meta(attribute)
        if len(values) > 1:
            fp = fingerprint(attribute, values)
            conflicts.append({
                "case_id": f"CASE-{fp}",
                "fingerprint": fp,
                "attribute": attribute,
                "label": label,
                "kind": kind,
                "severity": severity,
                "type": "value_conflict",
                "values": values,
                "claims": [asdict(c) for c in valid_claims],
            })
        for c in invalid_claims:
            fp = fingerprint(attribute, [f"INVALID:{c.value}"])
            conflicts.append({
                "case_id": f"CASE-{fp}",
                "fingerprint": fp,
                "attribute": attribute,
                "label": label,
                "kind": kind,
                "severity": severity,
                "type": "invalid_value",
                "values": [c.value],
                "invalid_reason": c.invalid_reason,
                "claims": [asdict(c)],
            })
    conflicts.sort(key=lambda c: (SEVERITY_ORDER.get(c["severity"], 9), c["attribute"], c["case_id"]))
    return conflicts


# ---------------------------------------------------------------------------
# 판례·판결 저장소 (JSONL)
# ---------------------------------------------------------------------------
class CourtError(Exception):
    pass


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            raise CourtError(f"데이터 파일 깨짐: {path} {i}행 JSON 해석 실패 ({e})")
        if not isinstance(row, dict):
            raise CourtError(f"데이터 파일 깨짐: {path} {i}행이 JSON 객체가 아님")
        rows.append(row)
    return rows


def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_precedents(data_dir: Path) -> dict[str, dict]:
    """지문 -> 최신 판례."""
    out: dict[str, dict] = {}
    for row in _load_jsonl(data_dir / "precedents.jsonl"):
        fp = row.get("fingerprint")
        if fp:
            out[fp] = row
    return out


def load_verdicts(data_dir: Path) -> list[dict]:
    return _load_jsonl(data_dir / "verdicts.jsonl")


def attach_precedents(conflicts: list[dict], precedents: dict[str, dict]) -> None:
    by_attr: dict[str, list[dict]] = {}
    for p in precedents.values():
        by_attr.setdefault(p.get("attribute", ""), []).append(p)
    for c in conflicts:
        exact = precedents.get(c["fingerprint"])
        c["precedent"] = exact
        c["related_precedents"] = [p for p in by_attr.get(c["attribute"], [])
                                   if p.get("fingerprint") != c["fingerprint"]]
        c["status"] = "precedent_covered" if exact else "open"


def uncovered(conflicts: list[dict]) -> list[dict]:
    return [c for c in conflicts if c["status"] == "open"]


# ---------------------------------------------------------------------------
# 사건 파일·리포트 렌더링
# ---------------------------------------------------------------------------
STATUS_LABEL = {"open": "미결", "precedent_covered": "판결 완료(판례 적용)"}


def _short_source(source: str) -> str:
    try:
        return str(Path(source).relative_to(HOME))
    except ValueError:
        return source


def render_case(conflict: dict) -> str:
    c = conflict
    lines = []
    lines.append(f"# 사건 {c['case_id']} — {c['attribute']}")
    lines.append("")
    lines.append(f"- 속성: `{c['attribute']}` ({c['label']}, 종류 {c['kind']})")
    lines.append(f"- 유형: {'값 충돌' if c['type'] == 'value_conflict' else '무효 값'}")
    lines.append(f"- 심각도: {c['severity']}")
    lines.append(f"- 상태: {STATUS_LABEL.get(c['status'], c['status'])}")
    lines.append(f"- 지문(fingerprint): `{c['fingerprint']}`")
    if c["type"] == "invalid_value":
        lines.append(f"- 무효 사유: {c.get('invalid_reason', '')}")
    lines.append("")
    lines.append("## 충돌 값")
    lines.append("")
    lines.append("| 값 | 주장 수 | 출처 파일 |")
    lines.append("|---|---|---|")
    for v in c["values"]:
        cs = [x for x in c["claims"] if x["value"] == v]
        srcs = ", ".join(sorted({_short_source(x["source"]) for x in cs}))
        lines.append(f"| `{v}` | {len(cs)} | {srcs} |")
    lines.append("")
    lines.append("## 증거 (원문 인용)")
    for v in c["values"]:
        lines.append("")
        lines.append(f"### 값 `{v}`")
        for x in [x for x in c["claims"] if x["value"] == v]:
            loc = f"{_short_source(x['source'])}:{x['line']}" if x["line"] else f"{_short_source(x['source'])} (파생 주장)"
            lines.append("")
            lines.append(f"- 출처: `{loc}` (추출기: {x['extractor']}, 원문 표기: `{x['raw']}`)")
            lines.append(f"> {x['quote']}")
    lines.append("")
    lines.append("## 판례")
    lines.append("")
    if c.get("precedent"):
        p = c["precedent"]
        lines.append(f"- 적용 판례: 채택 값 `{p['adopted_value']}` (판결일 {p['decided_at']}, 사건 {p['case_id']})")
        lines.append(f"- 근거: {p['reason']}")
        if p.get("action"):
            lines.append(f"- 행동 변화: {p['action']}")
    else:
        lines.append("- 적용 가능한 판례 없음.")
    for p in c.get("related_precedents", []):
        lines.append(f"- 관련 판례(같은 속성, 다른 값 조합): 채택 값 `{p['adopted_value']}` "
                     f"(값 조합 {p.get('values')}, 판결일 {p['decided_at']}) — 근거: {p['reason']}")
    lines.append("")
    lines.append("## 판결")
    lines.append("")
    if c.get("precedent"):
        p = c["precedent"]
        lines.append(f"- 채택 값: `{p['adopted_value']}`")
        lines.append(f"- 기각 값: {', '.join('`' + v + '`' for v in c['values'] if v != p['adopted_value']) or '없음'}")
        lines.append(f"- 왜 바뀌었는가: {p['reason']}")
        lines.append(f"- 행동 변화: {p.get('action') or '(기록 없음)'}")
        lines.append(f"- 판결자: {p.get('decided_by', '')} / 판결일: {p['decided_at']}")
    else:
        lines.append("- 아직 판결 없음. 아래 명령으로 판결을 기록하라.")
        lines.append("")
        lines.append(f"```bash\npython3 court.py verdict --case {c['case_id']} --adopt <채택 값> "
                     f"--reason \"<근거>\" --action \"<행동 변화>\"\n```")
    lines.append("")
    return "\n".join(lines)


def render_scan_report(scan: dict) -> str:
    conflicts = scan["conflicts"]
    open_cases = uncovered(conflicts)
    lines = []
    lines.append("# 기억 충돌 재판소 — 스캔 리포트")
    lines.append("")
    lines.append(f"- 스캔 시각: {scan['scanned_at']}")
    lines.append(f"- 입력 파일: {', '.join('`' + _short_source(f) + '`' for f in scan['files'])}")
    lines.append(f"- 추출 주장: {len(scan['claims'])}건 "
                 f"(현재 주장 {sum(1 for c in scan['claims'] if c['temporal'] == 'current')}건, "
                 f"과거 서술 {sum(1 for c in scan['claims'] if c['temporal'] == 'historical')}건)")
    lines.append(f"- 충돌 사건: {len(conflicts)}건 (미결 {len(open_cases)}건, 판례 적용 {len(conflicts) - len(open_cases)}건)")
    lines.append(f"- 게이트 판정: **{'통과' if not open_cases else '미결 충돌 있음'}**")
    lines.append("")
    if conflicts:
        lines.append("| 사건 | 속성 | 값 | 심각도 | 상태 |")
        lines.append("|---|---|---|---|---|")
        for c in conflicts:
            vals = " vs ".join(f"`{v}`" for v in c["values"])
            lines.append(f"| {c['case_id']} | `{c['attribute']}` | {vals} | {c['severity']} | {STATUS_LABEL.get(c['status'], c['status'])} |")
        lines.append("")
    else:
        lines.append("충돌 없음. 모든 고위험 속성이 일관되게 기록되어 있다.")
        lines.append("")
    lines.append("## 속성별 주장 요약")
    lines.append("")
    by_attr: dict[str, dict[str, int]] = {}
    for cl in scan["claims"]:
        if cl["temporal"] != "current":
            continue
        by_attr.setdefault(cl["attribute"], {})
        by_attr[cl["attribute"]][cl["value"]] = by_attr[cl["attribute"]].get(cl["value"], 0) + 1
    lines.append("| 속성 | 값 (주장 수) |")
    lines.append("|---|---|")
    for attr in sorted(by_attr):
        vals = ", ".join(f"`{v}`×{n}" for v, n in sorted(by_attr[attr].items()))
        lines.append(f"| `{attr}` | {vals} |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# changelog
# ---------------------------------------------------------------------------
def _scan_value_map(scan: dict) -> dict[str, list[str]]:
    out: dict[str, set[str]] = {}
    for cl in scan["claims"]:
        if cl["temporal"] == "current" and cl["valid"]:
            out.setdefault(cl["attribute"], set()).add(cl["value"])
    return {k: sorted(v) for k, v in out.items()}


def render_changelog(verdicts: list[dict], scans: list[dict]) -> str:
    lines = []
    lines.append("# 기억 변경 이력 (Memory Changelog)")
    lines.append("")
    lines.append("각 항목은 판결에 따라 채택된 값, 왜 바뀌었는지, 그리고 행동이 어떻게 달라지는지를 기록한다.")
    lines.append("")
    if not verdicts:
        lines.append("아직 판결 기록이 없다.")
        lines.append("")
    for v in sorted(verdicts, key=lambda x: x.get("decided_at", "")):
        rejected = [x for x in v.get("values", []) if x != v["adopted_value"]]
        lines.append(f"## {v['decided_at'][:10]} — `{v['attribute']}`")
        lines.append("")
        lines.append(f"- 변경: {' / '.join('`' + x + '`' for x in rejected) or '(없음)'} → **`{v['adopted_value']}`** (채택)")
        lines.append(f"- 왜 바뀌었는가: {v['reason']}")
        lines.append(f"- 행동 변화: {v.get('action') or '(기록 없음)'}")
        lines.append(f"- 사건: {v['case_id']} (지문 `{v['fingerprint']}`), 판결자: {v.get('decided_by', '')}")
        lines.append("")
    # 스캔 간 값 변경 감지 (미판결 변경 포함)
    lines.append("## 스캔 간 변경 감지")
    lines.append("")
    if len(scans) < 2:
        lines.append("- 비교할 이전 스캔이 없다 (스캔 2회 이상 필요).")
    else:
        prev, curr = _scan_value_map(scans[-2]), _scan_value_map(scans[-1])
        changed = []
        for attr in sorted(set(prev) | set(curr)):
            if prev.get(attr) != curr.get(attr):
                changed.append(attr)
        if not changed:
            lines.append("- 최근 두 스캔 사이에 속성 값 변화 없음.")
        verdict_attrs = {v["attribute"] for v in verdicts}
        for attr in changed:
            tag = "판결로 설명됨" if attr in verdict_attrs else "**미판결 변경 — 판결 필요**"
            lines.append(f"- `{attr}`: {prev.get(attr, [])} → {curr.get(attr, [])} ({tag})")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 명령 구현
# ---------------------------------------------------------------------------
def _now() -> str:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    except Exception:
        return datetime.now().astimezone().isoformat(timespec="seconds")


def _resolve_files(args) -> list[Path]:
    files = [Path(f).expanduser() for f in args.files] if args.files else [p for p in DEFAULT_FILES if p.exists()]
    if not files:
        raise CourtError("스캔할 입력 파일이 없다")
    for f in files:
        if not f.exists():
            raise CourtError(f"입력 파일 없음: {f}")
        if not f.is_file():
            raise CourtError(f"입력 경로가 파일이 아님: {f}")
    return files


def cmd_scan(args) -> int:
    files = _resolve_files(args)
    data_dir, cases_dir, output_dir = Path(args.data_dir), Path(args.cases_dir), Path(args.output_dir)
    precedents = load_precedents(data_dir)
    claims = extract_claims(files)
    conflicts = detect_conflicts(claims)
    attach_precedents(conflicts, precedents)
    scan = {
        "scanned_at": _now(),
        "files": [str(f) for f in files],
        "claims": [asdict(c) for c in claims],
        "conflicts": conflicts,
    }
    # 저장: 스캔 스냅샷, 최신 스캔, 주장 목록, 리포트, 사건 파일
    scans_dir = data_dir / "scans"
    scans_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    (scans_dir / f"scan-{stamp}.json").write_text(json.dumps(scan, ensure_ascii=False, indent=2), encoding="utf-8")
    (data_dir / "latest_scan.json").write_text(json.dumps(scan, ensure_ascii=False, indent=2), encoding="utf-8")
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "claims.json").write_text(json.dumps(scan["claims"], ensure_ascii=False, indent=2), encoding="utf-8")
    report = render_scan_report(scan)
    (output_dir / "scan_report.md").write_text(report, encoding="utf-8")
    cases_dir.mkdir(parents=True, exist_ok=True)
    current_ids = {c["case_id"] for c in conflicts}
    for old in cases_dir.glob("CASE-*.md"):
        if old.stem not in current_ids:
            old.unlink()
    for c in conflicts:
        (cases_dir / f"{c['case_id']}.md").write_text(render_case(c), encoding="utf-8")
    open_cases = uncovered(conflicts)
    if args.json:
        print(json.dumps({"scanned_at": scan["scanned_at"], "claims": len(claims),
                          "conflicts": len(conflicts), "open": len(open_cases),
                          "cases": [c["case_id"] for c in conflicts]}, ensure_ascii=False, indent=2))
    else:
        print(report)
        print(f"주장 {len(claims)}건, 충돌 {len(conflicts)}건 (미결 {len(open_cases)}건). "
              f"사건 파일: {cases_dir} / 리포트: {output_dir / 'scan_report.md'}")
    return 1 if open_cases else 0


def _load_latest_scan(data_dir: Path) -> dict:
    path = data_dir / "latest_scan.json"
    if not path.exists():
        raise CourtError("스캔 기록 없음 — 먼저 `court.py scan`을 실행하라")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise CourtError(f"최신 스캔 파일 깨짐: {path} ({e})")


def cmd_cases(args) -> int:
    scan = _load_latest_scan(Path(args.data_dir))
    conflicts = scan["conflicts"]
    if args.status != "all":
        conflicts = [c for c in conflicts if c["status"] == args.status]
    if args.json:
        print(json.dumps(conflicts, ensure_ascii=False, indent=2))
        return 0
    if not conflicts:
        print("해당 상태의 사건 없음.")
        return 0
    print("| 사건 | 속성 | 값 | 심각도 | 상태 |")
    print("|---|---|---|---|---|")
    for c in conflicts:
        vals = " vs ".join(f"`{v}`" for v in c["values"])
        print(f"| {c['case_id']} | `{c['attribute']}` | {vals} | {c['severity']} | {STATUS_LABEL.get(c['status'], c['status'])} |")
    return 0


def cmd_show(args) -> int:
    cases_dir = Path(args.cases_dir)
    path = cases_dir / f"{args.case}.md"
    if not path.exists():
        raise CourtError(f"사건 파일 없음: {path} (먼저 scan을 실행했는지 확인)")
    print(path.read_text(encoding="utf-8"))
    return 0


def cmd_verdict(args) -> int:
    data_dir, cases_dir = Path(args.data_dir), Path(args.cases_dir)
    scan = _load_latest_scan(data_dir)
    conflict = next((c for c in scan["conflicts"] if c["case_id"] == args.case), None)
    if conflict is None:
        raise CourtError(f"사건 없음: {args.case} (최신 스캔에 없는 사건 ID)")
    if not args.reason.strip():
        raise CourtError("판결 근거(--reason)가 비어 있다")
    if conflict["type"] == "value_conflict" and args.adopt not in conflict["values"] and not args.allow_new:
        raise CourtError(f"채택 값 '{args.adopt}'이 충돌 값 목록 {conflict['values']}에 없다. "
                         f"제3의 값을 채택하려면 --allow-new를 붙여라")
    verdict = {
        "case_id": conflict["case_id"],
        "fingerprint": conflict["fingerprint"],
        "attribute": conflict["attribute"],
        "values": conflict["values"],
        "adopted_value": args.adopt,
        "reason": args.reason.strip(),
        "action": (args.action or "").strip(),
        "decided_by": args.by,
        "decided_at": _now(),
    }
    _append_jsonl(data_dir / "verdicts.jsonl", verdict)
    _append_jsonl(data_dir / "precedents.jsonl", verdict)
    # 사건 파일 갱신
    precedents = load_precedents(data_dir)
    attach_precedents(scan["conflicts"], precedents)
    (data_dir / "latest_scan.json").write_text(json.dumps(scan, ensure_ascii=False, indent=2), encoding="utf-8")
    cases_dir.mkdir(parents=True, exist_ok=True)
    updated = next(c for c in scan["conflicts"] if c["case_id"] == args.case)
    (cases_dir / f"{args.case}.md").write_text(render_case(updated), encoding="utf-8")
    print(f"판결 기록 완료: {args.case} — `{conflict['attribute']}` 채택 값 `{args.adopt}` (판례 지문 {conflict['fingerprint']})")
    return 0


def cmd_precedents(args) -> int:
    precedents = load_precedents(Path(args.data_dir))
    if args.json:
        print(json.dumps(list(precedents.values()), ensure_ascii=False, indent=2))
        return 0
    if not precedents:
        print("판례 없음.")
        return 0
    print("| 지문 | 속성 | 값 조합 | 채택 값 | 판결일 |")
    print("|---|---|---|---|---|")
    for fp in sorted(precedents):
        p = precedents[fp]
        print(f"| `{fp}` | `{p['attribute']}` | {', '.join(p.get('values', []))} | `{p['adopted_value']}` | {p['decided_at'][:10]} |")
    return 0


def cmd_claims(args) -> int:
    scan = _load_latest_scan(Path(args.data_dir))
    claims = scan["claims"]
    if args.attr:
        claims = [c for c in claims if c["attribute"].startswith(args.attr)]
    if args.json:
        print(json.dumps(claims, ensure_ascii=False, indent=2))
        return 0
    print("| 속성 | 값 | 출처 | 시간성 |")
    print("|---|---|---|---|")
    for c in claims:
        loc = f"{_short_source(c['source'])}:{c['line']}" if c["line"] else f"{_short_source(c['source'])} (파생)"
        print(f"| `{c['attribute']}` | `{c['value']}` | {loc} | {c['temporal']} |")
    print(f"\n총 {len(claims)}건")
    return 0


def cmd_changelog(args) -> int:
    data_dir, output_dir = Path(args.data_dir), Path(args.output_dir)
    verdicts = load_verdicts(data_dir)
    scans = []
    scans_dir = data_dir / "scans"
    if scans_dir.exists():
        for p in sorted(scans_dir.glob("scan-*.json")):
            try:
                scans.append(json.loads(p.read_text(encoding="utf-8")))
            except json.JSONDecodeError as e:
                raise CourtError(f"스캔 스냅샷 깨짐: {p} ({e})")
    text = render_changelog(verdicts, scans)
    out = Path(args.out) if args.out else output_dir / "CHANGELOG.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"changelog 저장: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="기억 충돌 재판소 (Memory Court)")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
        p.add_argument("--cases-dir", default=str(DEFAULT_CASES_DIR))
        p.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))

    p = sub.add_parser("scan", help="주장 추출 + 충돌 탐지 + 사건 파일 생성")
    common(p)
    p.add_argument("--files", nargs="*", default=None, help="스캔할 파일 목록 (기본: MEMORY.md, roster.md, elite-agents.md)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("cases", help="사건 목록")
    common(p)
    p.add_argument("--status", choices=["all", "open", "precedent_covered"], default="all")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_cases)

    p = sub.add_parser("show", help="사건 파일 출력")
    common(p)
    p.add_argument("--case", required=True)
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("verdict", help="판결 기록 (판례로 저장)")
    common(p)
    p.add_argument("--case", required=True)
    p.add_argument("--adopt", required=True, help="채택 값")
    p.add_argument("--reason", required=True, help="판결 근거 (왜 이 값인가)")
    p.add_argument("--action", default="", help="행동 변화 (이후 어떻게 행동이 달라지는가)")
    p.add_argument("--by", default="루카", help="판결자")
    p.add_argument("--allow-new", action="store_true", help="충돌 값 목록에 없는 제3의 값 채택 허용")
    p.set_defaults(func=cmd_verdict)

    p = sub.add_parser("precedents", help="판례 목록")
    common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_precedents)

    p = sub.add_parser("claims", help="추출된 주장 목록")
    common(p)
    p.add_argument("--attr", default=None, help="속성 접두사 필터")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_claims)

    p = sub.add_parser("changelog", help="변경 이력 생성")
    common(p)
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_changelog)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except CourtError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
