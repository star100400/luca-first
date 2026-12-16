#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Claim Watchtower (주장 감시탑) — 루루 크루 정보탐색부.

보고서에 인용된 주장이 시간이 지나도 여전히 유효한지 감시하는 도구.
주장을 SQLite 레지스트리에 등록하고 근거(Evidence)의 스냅샷 해시를 봉인한 뒤,
재검증 시 해시 변경·링크 사망·유효기간 만료·논문 철회를 탐지해
영향을 받는 보고서 경고 목록을 생성한다. 조사 과정 전체는 재현성 캡슐
(JSON/마크다운, SHA-256 봉인 해시 포함)로 봉인할 수 있다.

서브커맨드:
  init            레지스트리(DB) 초기화
  register        주장 등록 (+ 근거 스냅샷 해시 저장)
  list            등록 주장 목록
  show            주장 1건 상세 (스냅샷·검증 로그 포함)
  snapshot        근거를 다시 가져와 기준 해시를 새로 설정 (명시적 재기준)
  check           재검증: 해시 diff · 링크 사망 · 만료 · 철회(hunter 연동)
  warnings        영향받는 보고서 경고 목록 (만료·변경·사망·철회 주장 인용 보고서)
  capsule         재현성 캡슐 생성 (주장·근거·해시·검증 로그 봉인)
  verify-capsule  캡슐 봉인 해시 검증 (변조 탐지)

종료 코드 (검수 게이트):
  0 = 정상 (경고 없음 / 캡슐 무결)
  1 = 경고 있음 (만료·변경·링크 사망·철회·정정 중 하나 이상) / 캡슐 변조
  2 = 사용법·입력·파일 오류 (중복 등록, 잘못된 등급/날짜, 없는 ID 등)
  3 = 경고는 없으나 판정불가 있음 (네트워크 실패, 기준 해시 없음 등)

변동성 등급과 기본값:
  고(high)   : 기본 유효기간 7일,   재검증 권장 간격 1일
  중(medium) : 기본 유효기간 30일,  재검증 권장 간격 7일
  저(low)    : 기본 유효기간 180일, 재검증 권장 간격 30일

근거 가져오기:
  - http(s) URL: 표준 라이브러리 urllib로 본문을 가져온다.
  - file:// URL 또는 --evidence-file: 로컬 파일을 읽는다 (테스트·오프라인용).
  - 해시는 정규화 본문(HTML 태그 제거 + 공백 접기) 기준 SHA-256이다.
    공백만 바뀐 경우는 변경으로 보지 않는다. 원본 해시도 함께 저장한다.
  - 네트워크 실패는 크래시가 아니라 판정불가(inconclusive)로 기록한다.
    HTTP 404/410은 링크 사망(dead), 그 외 4xx/5xx·연결 오류는 판정불가.

철회 연동: DOI가 있는 주장은 hunter.py retraction-check를 서브프로세스로
호출한다 (exit 1=철회·정정, 0=깨끗함, 3=판정불가). hunter를 찾을 수 없으면
판정불가로 기록하고 계속 진행한다.

의존성: Python 3 표준 라이브러리만 사용.
"""
import argparse
import hashlib
import html as html_mod
import json
import re
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

KST = timezone(timedelta(hours=9))
VERSION = "1.0.0"
TOOL_NAME = "claim-watchtower"

VOLATILITY_ALIASES = {
    "고": "high", "high": "high", "h": "high",
    "중": "medium", "medium": "medium", "m": "medium", "mid": "medium",
    "저": "low", "low": "low", "l": "low",
}
VOLATILITY_LABEL = {"high": "고", "medium": "중", "low": "저"}
DEFAULT_TTL_DAYS = {"high": 7, "medium": 30, "low": 180}
RECHECK_INTERVAL_DAYS = {"high": 1, "medium": 7, "low": 30}

STATUS_LABEL = {
    "ok": "정상", "changed": "근거 변경", "expired": "만료", "dead": "링크 사망",
    "retracted": "철회", "corrected": "정정", "inconclusive": "판정불가",
}
WARNING_STATUSES = {"changed", "expired", "dead", "retracted", "corrected"}
WARNING_RESULTS = {"changed", "expired", "dead", "retracted", "corrected"}
# 상태 우선순위 (높을수록 심각)
STATUS_PRIORITY = {"ok": 0, "inconclusive": 1, "changed": 2, "expired": 3,
                   "corrected": 4, "dead": 5, "retracted": 6}

UA = "LuluCrew-ClaimWatchtower/1.0"
DEFAULT_DB = Path(__file__).resolve().parent / "watchtower.db"
DEFAULT_HUNTER = Path(__file__).resolve().parent.parent / "hunter" / "hunter.py"

SCHEMA = """
CREATE TABLE IF NOT EXISTS claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_text TEXT NOT NULL,
    evidence_url TEXT NOT NULL DEFAULT '',
    evidence_file TEXT,
    doi TEXT,
    volatility TEXT NOT NULL CHECK (volatility IN ('high','medium','low')),
    report TEXT NOT NULL DEFAULT '',
    valid_from TEXT NOT NULL,
    valid_until TEXT NOT NULL,
    baseline_hash TEXT,
    baseline_at TEXT,
    status TEXT NOT NULL DEFAULT 'ok',
    last_checked_at TEXT,
    last_batch TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (claim_text, evidence_url, report)
);
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL REFERENCES claims(id),
    fetched_at TEXT NOT NULL,
    source TEXT NOT NULL,
    http_status INTEGER,
    raw_hash TEXT,
    norm_hash TEXT,
    content_len INTEGER,
    error TEXT,
    is_baseline INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL REFERENCES claims(id),
    batch TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    check_type TEXT NOT NULL,
    result TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    old_hash TEXT,
    new_hash TEXT
);
CREATE INDEX IF NOT EXISTS idx_snapshots_claim ON snapshots(claim_id);
CREATE INDEX IF NOT EXISTS idx_checks_claim ON checks(claim_id, batch);
"""


class UsageError(Exception):
    """사용법·입력 오류 (종료 코드 2)."""


def eprint(*a):
    print(*a, file=sys.stderr)


def now_kst():
    return datetime.now(KST)


def fmt_dt(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S KST")


def parse_now(raw):
    """--now 값(YYYY-MM-DD 또는 ISO 일시)을 KST datetime으로. 없으면 실제 현재."""
    if not raw:
        return now_kst()
    s = str(raw).strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            d = datetime.strptime(s, "%Y-%m-%d")
            return d.replace(hour=12, tzinfo=KST)
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=KST)
        return d.astimezone(KST)
    except ValueError:
        raise UsageError(f"날짜 형식 오류: {raw!r} (YYYY-MM-DD 또는 ISO 일시 필요)")


def parse_date(raw, what="날짜"):
    s = str(raw).strip()
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        raise UsageError(f"{what} 형식 오류: {raw!r} (YYYY-MM-DD 필요, 실재하는 날짜여야 함)")


def normalize_volatility(raw):
    key = str(raw or "").strip().lower()
    if key in VOLATILITY_ALIASES:
        return VOLATILITY_ALIASES[key]
    raise UsageError(f"변동성 등급 오류: {raw!r} (고/중/저 또는 high/medium/low 중 하나)")


# ---------------------------------------------------------------------------
# DB
# ---------------------------------------------------------------------------

def connect(db_path):
    p = Path(db_path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p))
    except (OSError, sqlite3.Error) as e:
        raise UsageError(f"DB 열기 실패: {p} ({e})")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        conn.commit()
    except sqlite3.Error as e:
        raise UsageError(f"DB 초기화 실패 (손상된 DB일 수 있음): {p} ({e})")
    return conn


def get_claim(conn, claim_id):
    try:
        cid = int(claim_id)
    except (TypeError, ValueError):
        raise UsageError(f"주장 ID 형식 오류: {claim_id!r} (정수 필요)")
    row = conn.execute("SELECT * FROM claims WHERE id = ?", (cid,)).fetchone()
    if row is None:
        raise UsageError(f"주장 ID 없음: {cid} (list로 등록된 ID를 확인하라)")
    return row


def claim_dict(row):
    d = dict(row)
    d["volatility_label"] = VOLATILITY_LABEL.get(d["volatility"], d["volatility"])
    d["status_label"] = STATUS_LABEL.get(d["status"], d["status"])
    return d


# ---------------------------------------------------------------------------
# 근거 가져오기 + 해시
# ---------------------------------------------------------------------------

def normalize_content(raw_bytes):
    """본문 정규화: 디코드 → HTML이면 태그 제거 → 공백 접기. (정규화 텍스트, 원본 해시, 정규화 해시)"""
    raw_hash = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8", "replace")
    if "<" in text and ">" in text:
        text = re.sub(r"(?is)<script.*?</script>", " ", text)
        text = re.sub(r"(?is)<style.*?</style>", " ", text)
        text = re.sub(r"(?is)<noscript.*?</noscript>", " ", text)
        text = re.sub(r"(?s)<[^>]+>", " ", text)
        text = html_mod.unescape(text)
    text = re.sub(r"[\s\u00a0\u200b\ufeff]+", " ", text).strip()
    norm_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return text, raw_hash, norm_hash


def classify_http_status(status):
    """HTTP 상태 → ok|dead|inconclusive. 404/410은 사망, 그 외 오류는 판정불가."""
    if status is None:
        return "inconclusive"
    if status < 400:
        return "ok"
    if status in (404, 410, 451):
        return "dead"
    return "inconclusive"


def fetch_evidence(claim, timeout=10.0):
    """근거 본문 가져오기. 절대 예외를 던지지 않는다 (우아한 실패).

    반환: {outcome: ok|dead|inconclusive, source, http_status, raw_bytes,
           raw_hash, norm_hash, content_len, error}
    """
    out = {"outcome": "inconclusive", "source": "", "http_status": None,
           "raw_bytes": None, "raw_hash": None, "norm_hash": None,
           "content_len": None, "error": ""}
    evidence_file = claim["evidence_file"] if isinstance(claim, dict) else claim["evidence_file"]
    url = claim["evidence_url"] or ""

    local_path = None
    if evidence_file:
        local_path = Path(evidence_file)
        out["source"] = f"file:{evidence_file}"
    elif url.startswith("file://"):
        local_path = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
        out["source"] = url

    if local_path is not None:
        try:
            data = local_path.read_bytes()
        except FileNotFoundError:
            out["outcome"] = "dead"
            out["error"] = f"로컬 근거 파일 없음 (링크 사망으로 처리): {local_path}"
            return out
        except OSError as e:
            out["outcome"] = "inconclusive"
            out["error"] = f"로컬 근거 파일 읽기 실패: {local_path} ({e})"
            return out
        _text, raw_hash, norm_hash = normalize_content(data)
        out.update(outcome="ok", raw_bytes=data, raw_hash=raw_hash,
                   norm_hash=norm_hash, content_len=len(data))
        return out

    if not url:
        out["error"] = "근거 URL/파일이 없음"
        return out
    scheme = urllib.parse.urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        out["error"] = f"지원하지 않는 URL 스킴: {scheme or '(없음)'} ({url})"
        return out
    out["source"] = url
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            out["http_status"] = resp.status
    except urllib.error.HTTPError as e:
        out["http_status"] = e.code
        out["outcome"] = classify_http_status(e.code)
        out["error"] = f"HTTP {e.code}: {url}"
        return out
    except Exception as e:  # URLError, timeout, SSL 등 — 전부 판정불가로 우아하게
        out["outcome"] = "inconclusive"
        out["error"] = f"네트워크 실패: {url} ({type(e).__name__}: {e})"
        return out
    if classify_http_status(out["http_status"]) != "ok":
        out["outcome"] = classify_http_status(out["http_status"])
        out["error"] = f"HTTP {out['http_status']}: {url}"
        return out
    _text, raw_hash, norm_hash = normalize_content(data)
    out.update(outcome="ok", raw_bytes=data, raw_hash=raw_hash,
               norm_hash=norm_hash, content_len=len(data))
    return out


def record_snapshot(conn, claim_id, fetch, at, is_baseline=False):
    conn.execute(
        "INSERT INTO snapshots (claim_id, fetched_at, source, http_status, raw_hash,"
        " norm_hash, content_len, error, is_baseline) VALUES (?,?,?,?,?,?,?,?,?)",
        (claim_id, fmt_dt(at), fetch["source"], fetch["http_status"], fetch["raw_hash"],
         fetch["norm_hash"], fetch["content_len"], fetch["error"] or None,
         1 if is_baseline else 0))


def set_baseline(conn, claim_id, fetch, at):
    conn.execute(
        "UPDATE claims SET baseline_hash = ?, baseline_at = ?, updated_at = ? WHERE id = ?",
        (fetch["norm_hash"], fmt_dt(at), fmt_dt(at), claim_id))


# ---------------------------------------------------------------------------
# 철회 연동 (hunter retraction-check)
# ---------------------------------------------------------------------------

def run_retraction_check(doi, hunter_path=None, mock_file=None, timeout=20.0):
    """hunter retraction-check 호출. 반환: (result, detail)
    result: clean|retracted|corrected|inconclusive
    """
    hp = Path(hunter_path) if hunter_path else DEFAULT_HUNTER
    if not hp.is_file():
        return "inconclusive", f"hunter를 찾을 수 없음: {hp} (철회 검사 판정불가)"
    cmd = [sys.executable, str(hp), "retraction-check", "--doi", doi,
           "--timeout", str(timeout)]
    if mock_file:
        cmd += ["--mock-file", str(mock_file)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 30)
    except Exception as e:
        return "inconclusive", f"hunter 실행 실패: {type(e).__name__}: {e}"
    out = (proc.stdout or "") + (proc.stderr or "")
    m = re.search(r"판정:\s*(\w+)", out)
    verdict = m.group(1) if m else ""
    first = next((ln.strip() for ln in out.splitlines() if "판정:" in ln), out.strip()[:200])
    if proc.returncode == 0 or verdict == "clean":
        return "clean", first or "철회·정정 기록 없음"
    if proc.returncode == 1 or verdict in ("retracted", "corrected"):
        if verdict == "corrected":
            return "corrected", first
        return "retracted", first
    return "inconclusive", f"hunter 판정불가 (exit {proc.returncode}): {first}"


# ---------------------------------------------------------------------------
# 재검증
# ---------------------------------------------------------------------------

def worst_status(results):
    """검사 결과 목록 → 대표 상태. 결과 어휘를 상태 어휘로 사상한다."""
    mapping = {"ok": "ok", "clean": "ok", "skipped": "ok", "expired": "expired",
               "changed": "changed", "dead": "dead", "retracted": "retracted",
               "corrected": "corrected", "inconclusive": "inconclusive", "error": "inconclusive"}
    best = "ok"
    for r in results:
        s = mapping.get(r, "inconclusive")
        if STATUS_PRIORITY[s] > STATUS_PRIORITY[best]:
            best = s
    return best


def check_claim(conn, claim, at, timeout=10.0, hunter_path=None, hunter_mock=None,
                do_retraction=True, fetch_override=None):
    """주장 1건 재검증. 검사 로그를 남기고 상태를 갱신한다. 반환: 결과 dict 목록."""
    cid = claim["id"]
    batch = uuid.uuid4().hex[:12]
    results = []

    def log(check_type, result, detail, old_hash=None, new_hash=None):
        conn.execute(
            "INSERT INTO checks (claim_id, batch, checked_at, check_type, result, detail,"
            " old_hash, new_hash) VALUES (?,?,?,?,?,?,?,?)",
            (cid, batch, fmt_dt(at), check_type, result, detail, old_hash, new_hash))
        results.append({"check_type": check_type, "result": result, "detail": detail})

    # 1) 만료 (유효기간 당일은 아직 유효, 다음 날부터 만료)
    valid_until = parse_date(claim["valid_until"], "valid_until")
    if at.date() > valid_until:
        log("expiry", "expired",
            f"유효기간 만료: valid_until={claim['valid_until']}, 검사일={at.date().isoformat()}")
    else:
        log("expiry", "ok",
            f"유효기간 내: valid_until={claim['valid_until']}, 검사일={at.date().isoformat()}")

    # 2) 링크 + 해시
    fetch = fetch_override if fetch_override is not None else fetch_evidence(claim, timeout=timeout)
    record_snapshot(conn, cid, fetch, at, is_baseline=False)
    if fetch["outcome"] == "dead":
        log("link", "dead", fetch["error"] or "링크 사망")
        log("hash", "skipped", "링크 사망으로 해시 비교 불가")
    elif fetch["outcome"] == "inconclusive":
        log("link", "inconclusive", fetch["error"] or "근거를 가져오지 못함 (판정불가)")
        log("hash", "inconclusive", "본문을 가져오지 못해 해시 비교 불가 — 기준 해시는 유지됨")
    else:
        log("link", "ok", f"근거 접근 정상 ({fetch['source']})")
        baseline = claim["baseline_hash"]
        if not baseline:
            set_baseline(conn, cid, fetch, at)
            conn.execute("UPDATE snapshots SET is_baseline = 1 WHERE id = (SELECT MAX(id) FROM snapshots WHERE claim_id = ?)", (cid,))
            log("hash", "ok", "기준 해시가 없어 이번 본문을 기준 해시로 신규 설정",
                new_hash=fetch["norm_hash"])
        elif fetch["norm_hash"] == baseline:
            log("hash", "ok", "정규화 해시 일치 (공백 등 사소한 차이는 무시됨)",
                old_hash=baseline, new_hash=fetch["norm_hash"])
        else:
            log("hash", "changed", "근거 본문이 기준 스냅샷과 다름 (해시 불일치)",
                old_hash=baseline, new_hash=fetch["norm_hash"])

    # 3) 철회 (DOI 있을 때만)
    doi = (claim["doi"] or "").strip()
    if doi and do_retraction:
        result, detail = run_retraction_check(doi, hunter_path=hunter_path,
                                              mock_file=hunter_mock)
        log("retraction", result, f"DOI {doi} — {detail}")
    elif doi:
        log("retraction", "skipped", "철회 검사 건너뜀 (--no-retraction)")
    else:
        log("retraction", "skipped", "DOI 없음 — 철회 검사 대상 아님")

    status = worst_status([r["result"] for r in results])
    conn.execute(
        "UPDATE claims SET status = ?, last_checked_at = ?, last_batch = ?, updated_at = ? WHERE id = ?",
        (status, fmt_dt(at), batch, fmt_dt(at), cid))
    conn.commit()
    return {"claim_id": cid, "status": status, "batch": batch, "results": results}


def claim_reasons(conn, claim, at):
    """경고 사유 목록: 마지막 검사 배치의 경고 결과 + 현재 시점 만료 재계산."""
    reasons = []
    cid = claim["id"]
    if claim["last_batch"]:
        rows = conn.execute(
            "SELECT check_type, result, detail FROM checks WHERE claim_id = ? AND batch = ?",
            (cid, claim["last_batch"])).fetchall()
        for r in rows:
            if r["result"] in WARNING_RESULTS:
                reasons.append({"check_type": r["check_type"], "result": r["result"],
                                "detail": r["detail"]})
    # 검사 이후 시간이 흘러 만료됐을 수 있으므로 만료는 항상 현재 시점으로 재계산
    valid_until = parse_date(claim["valid_until"], "valid_until")
    if at.date() > valid_until and not any(r["result"] == "expired" for r in reasons):
        reasons.append({"check_type": "expiry", "result": "expired",
                        "detail": f"유효기간 만료: valid_until={claim['valid_until']}, 기준일={at.date().isoformat()}"})
    return reasons


def is_inconclusive(conn, claim):
    if claim["status"] == "inconclusive":
        return True
    if claim["last_batch"]:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM checks WHERE claim_id = ? AND batch = ? AND result = 'inconclusive'",
            (claim["id"], claim["last_batch"])).fetchone()
        return row["n"] > 0
    return claim["baseline_hash"] is None


def due_for_check(claim, at):
    """변동성 등급별 재검증 권장 간격이 지났는가."""
    if not claim["last_checked_at"]:
        return True
    try:
        last = datetime.strptime(claim["last_checked_at"], "%Y-%m-%d %H:%M:%S KST").replace(tzinfo=KST)
    except ValueError:
        return True
    return (at - last).days >= RECHECK_INTERVAL_DAYS.get(claim["volatility"], 7)


# ---------------------------------------------------------------------------
# 캡슐
# ---------------------------------------------------------------------------

def build_capsule_payload(conn, claims, at, scope_desc):
    items = []
    for c in claims:
        d = claim_dict(c)
        snaps = [dict(r) for r in conn.execute(
            "SELECT * FROM snapshots WHERE claim_id = ? ORDER BY id", (c["id"],))]
        checks = [dict(r) for r in conn.execute(
            "SELECT * FROM checks WHERE claim_id = ? ORDER BY id", (c["id"],))]
        items.append({"claim": d, "snapshots": snaps, "verification_log": checks})
    return {
        "tool": TOOL_NAME,
        "version": VERSION,
        "kind": "reproducibility_capsule",
        "capsule_created_at": fmt_dt(at),
        "scope": scope_desc,
        "claim_count": len(items),
        "claims": items,
        "notes": [
            "이 캡슐은 조사 시점의 주장·근거·스냅샷 해시·검증 로그를 봉인한 재현성 기록이다.",
            "capsule_hash는 capsule_hash/seal 키를 제외한 전체 페이로드의 canonical JSON(SHA-256)이다.",
            "해시는 정규화 본문(HTML 태그 제거 + 공백 접기) 기준이며 원본 해시도 함께 기록된다.",
            "만료 판정: 검사일이 valid_until 다음 날부터 만료 (당일은 유효).",
        ],
    }


def seal_capsule(payload):
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    sealed = dict(payload)
    sealed["capsule_hash"] = digest
    sealed["seal"] = {"algorithm": "sha256-canonical-json", "capsule_hash": digest,
                      "sealed_keys_excluded": ["capsule_hash", "seal"]}
    return sealed


def verify_capsule_data(data):
    """(무결여부, 기대해시, 기록해시, 사유)"""
    if not isinstance(data, dict):
        return False, None, None, "캡슐 최상위 형식이 객체가 아님"
    recorded = data.get("capsule_hash")
    if not recorded:
        return False, None, None, "capsule_hash 없음 — 봉인되지 않은 캡슐"
    payload = {k: v for k, v in data.items() if k not in ("capsule_hash", "seal")}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if expected == recorded:
        return True, expected, recorded, "봉인 해시 일치"
    return False, expected, recorded, "봉인 해시 불일치 — 캡슐 내용이 봉인 이후 변경됨 (변조 의심)"


def render_capsule_md(sealed):
    lines = []
    lines.append("# 재현성 캡슐 (Claim Watchtower)")
    lines.append("")
    lines.append(f"- 생성: {sealed['capsule_created_at']}")
    lines.append(f"- 도구: {sealed['tool']} v{sealed['version']}")
    lines.append(f"- 범위: {sealed['scope']}")
    lines.append(f"- 주장 수: {sealed['claim_count']}건")
    lines.append(f"- **봉인 해시 (capsule_hash): `{sealed['capsule_hash']}`**")
    lines.append("- 검증: `watchtower.py verify-capsule <캡슐.json>` (JSON 캡슐이 봉인 검증 대상)")
    lines.append("")
    for item in sealed["claims"]:
        c = item["claim"]
        lines.append(f"## 주장 #{c['id']}: {c['claim_text']}")
        lines.append("")
        lines.append(f"- 소속 보고서: {c['report'] or '(미지정)'}")
        lines.append(f"- 근거 URL: {c['evidence_url'] or '(없음)'}")
        if c.get("evidence_file"):
            lines.append(f"- 근거 파일: {c['evidence_file']}")
        lines.append(f"- DOI: {c['doi'] or '(없음)'}")
        lines.append(f"- 변동성: {c['volatility_label']} ({c['volatility']})")
        lines.append(f"- 유효기간: {c['valid_from']} ~ {c['valid_until']}")
        lines.append(f"- 상태: {c['status_label']} ({c['status']})")
        lines.append(f"- 기준 해시: `{c['baseline_hash'] or '(없음)'}` (기준 설정: {c['baseline_at'] or '-'})")
        lines.append(f"- 등록: {c['created_at']} / 마지막 검사: {c['last_checked_at'] or '-'}")
        lines.append("")
        lines.append("### 스냅샷 해시 이력")
        lines.append("")
        if item["snapshots"]:
            lines.append("| # | 시각 | 출처 | HTTP | 정규화 해시 | 원본 해시 | 길이 | 기준 | 오류 |")
            lines.append("|---|---|---|---|---|---|---|---|---|")
            for s in item["snapshots"]:
                lines.append(
                    f"| {s['id']} | {s['fetched_at']} | {s['source']} | {s['http_status'] or '-'} "
                    f"| `{(s['norm_hash'] or '-')[:16]}…` | `{(s['raw_hash'] or '-')[:16]}…` "
                    f"| {s['content_len'] if s['content_len'] is not None else '-'} "
                    f"| {'★' if s['is_baseline'] else ''} | {s['error'] or ''} |")
        else:
            lines.append("(스냅샷 없음)")
        lines.append("")
        lines.append("### 검증 로그")
        lines.append("")
        if item["verification_log"]:
            lines.append("| 시각 | 검사 | 결과 | 상세 |")
            lines.append("|---|---|---|---|")
            for v in item["verification_log"]:
                detail = str(v["detail"]).replace("|", "\\|")
                lines.append(f"| {v['checked_at']} | {v['check_type']} | {v['result']} | {detail} |")
        else:
            lines.append("(검증 로그 없음 — 아직 check를 실행하지 않음)")
        lines.append("")
    lines.append("## 봉인 방식")
    lines.append("")
    for n in sealed["notes"]:
        lines.append(f"- {n}")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI 명령
# ---------------------------------------------------------------------------

def cmd_init(args):
    conn = connect(args.db)
    n = conn.execute("SELECT COUNT(*) AS n FROM claims").fetchone()["n"]
    print(f"[init] 레지스트리 준비 완료: {args.db} (등록 주장 {n}건)")
    conn.close()
    return 0


def cmd_register(args):
    at = parse_now(args.now)
    claim_text = (args.claim or "").strip()
    if not claim_text:
        raise UsageError("주장 본문이 비어 있음 (--claim 필수)")
    volatility = normalize_volatility(args.volatility)
    url = (args.url or "").strip()
    evidence_file = (args.evidence_file or "").strip() or None
    if not url and not evidence_file:
        raise UsageError("근거가 필요함: --url 또는 --evidence-file 중 하나")
    if url:
        scheme = urllib.parse.urlparse(url).scheme.lower()
        if scheme not in ("http", "https", "file"):
            raise UsageError(f"근거 URL 스킴 오류: {url!r} (http/https/file 필요)")
    if args.valid_until and args.valid_days is not None:
        raise UsageError("--valid-until과 --valid-days는 함께 쓸 수 없음")
    if args.valid_days is not None and args.valid_days < 0:
        raise UsageError("--valid-days는 0 이상이어야 함")
    valid_from = at.date()
    if args.valid_until:
        valid_until = parse_date(args.valid_until, "--valid-until")
    elif args.valid_days is not None:
        valid_until = valid_from + timedelta(days=args.valid_days)
    else:
        valid_until = valid_from + timedelta(days=DEFAULT_TTL_DAYS[volatility])
    if valid_until < valid_from:
        raise UsageError(f"유효기간 종료일({valid_until})이 시작일({valid_from})보다 빠름")

    conn = connect(args.db)
    try:
        cur = conn.execute(
            "INSERT INTO claims (claim_text, evidence_url, evidence_file, doi, volatility,"
            " report, valid_from, valid_until, status, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (claim_text, url, evidence_file, (args.doi or "").strip() or None, volatility,
             (args.report or "").strip(), valid_from.isoformat(), valid_until.isoformat(),
             "ok", fmt_dt(at), fmt_dt(at)))
        cid = cur.lastrowid
        conn.commit()
    except sqlite3.IntegrityError:
        row = conn.execute(
            "SELECT id FROM claims WHERE claim_text = ? AND evidence_url = ? AND report = ?",
            (claim_text, url, (args.report or "").strip())).fetchone()
        conn.close()
        raise UsageError(f"중복 등록 거부: 같은 주장+근거+보고서가 이미 등록됨 (기존 ID {row['id'] if row else '?'})")

    claim = get_claim(conn, cid)
    snap_note = "스냅샷 건너뜀 (--no-snapshot)"
    if not args.no_snapshot:
        fetch = fetch_evidence(claim, timeout=args.timeout)
        record_snapshot(conn, cid, fetch, at, is_baseline=(fetch["outcome"] == "ok"))
        if fetch["outcome"] == "ok":
            set_baseline(conn, cid, fetch, at)
            snap_note = f"기준 해시 저장: {fetch['norm_hash'][:16]}… ({fetch['source']})"
        elif fetch["outcome"] == "dead":
            conn.execute("UPDATE claims SET status = 'dead', updated_at = ? WHERE id = ?", (fmt_dt(at), cid))
            snap_note = f"경고: 등록 시점에 근거 링크 사망 — {fetch['error']}"
        else:
            conn.execute("UPDATE claims SET status = 'inconclusive', updated_at = ? WHERE id = ?", (fmt_dt(at), cid))
            snap_note = f"경고: 근거를 가져오지 못해 기준 해시 없음 (판정불가로 등록) — {fetch['error']}"
        conn.commit()
    claim = get_claim(conn, cid)
    print(f"[register] 주장 #{cid} 등록 완료")
    print(f"  주장: {claim_text}")
    print(f"  보고서: {claim['report'] or '(미지정)'} | 변동성: {VOLATILITY_LABEL[volatility]}({volatility})"
          f" | 유효기간: {claim['valid_from']} ~ {claim['valid_until']}")
    print(f"  {snap_note}")
    print(f"  상태: {STATUS_LABEL.get(claim['status'], claim['status'])}")
    if args.json:
        print(json.dumps(claim_dict(claim), ensure_ascii=False, indent=2))
    conn.close()
    return 0


def cmd_list(args):
    at = parse_now(args.now)
    conn = connect(args.db)
    rows = conn.execute("SELECT * FROM claims ORDER BY id").fetchall()
    if args.report is not None:
        rows = [r for r in rows if r["report"] == args.report]
    if args.status:
        rows = [r for r in rows if r["status"] == args.status]
    if args.json:
        out = []
        for r in rows:
            d = claim_dict(r)
            d["reasons"] = claim_reasons(conn, r, at)
            d["due_for_check"] = due_for_check(r, at)
            out.append(d)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        conn.close()
        return 0
    if not rows:
        print("[list] 등록된 주장이 없음")
        conn.close()
        return 0
    print(f"[list] 주장 {len(rows)}건 (기준일 {at.date().isoformat()})")
    for r in rows:
        reasons = claim_reasons(conn, r, at)
        warn = ",".join(sorted({x["result"] for x in reasons})) or "-"
        due = "재검증시기" if due_for_check(r, at) else ""
        print(f"  #{r['id']} [{STATUS_LABEL.get(r['status'], r['status'])}] {r['claim_text'][:50]}")
        print(f"      보고서={r['report'] or '(미지정)'} 변동성={VOLATILITY_LABEL[r['volatility']]}"
              f" 유효~{r['valid_until']} 경고={warn} {due}")
    conn.close()
    return 0


def cmd_show(args):
    conn = connect(args.db)
    claim = get_claim(conn, args.id)
    d = claim_dict(claim)
    d["snapshots"] = [dict(r) for r in conn.execute(
        "SELECT * FROM snapshots WHERE claim_id = ? ORDER BY id", (claim["id"],))]
    d["verification_log"] = [dict(r) for r in conn.execute(
        "SELECT * FROM checks WHERE claim_id = ? ORDER BY id", (claim["id"],))]
    if args.json:
        print(json.dumps(d, ensure_ascii=False, indent=2))
    else:
        print(f"[show] 주장 #{d['id']}: {d['claim_text']}")
        print(f"  보고서: {d['report'] or '(미지정)'} | 상태: {d['status_label']} | 변동성: {d['volatility_label']}")
        print(f"  근거: {d['evidence_url'] or d['evidence_file'] or '(없음)'} | DOI: {d['doi'] or '(없음)'}")
        print(f"  유효기간: {d['valid_from']} ~ {d['valid_until']} | 기준 해시: {d['baseline_hash'] or '(없음)'}")
        print(f"  스냅샷 {len(d['snapshots'])}건, 검증 로그 {len(d['verification_log'])}건")
        for v in d["verification_log"][-8:]:
            print(f"    - {v['checked_at']} {v['check_type']}: {v['result']} — {v['detail']}")
    conn.close()
    return 0


def cmd_snapshot(args):
    at = parse_now(args.now)
    conn = connect(args.db)
    claim = get_claim(conn, args.id)
    fetch = fetch_evidence(claim, timeout=args.timeout)
    record_snapshot(conn, claim["id"], fetch, at, is_baseline=(fetch["outcome"] == "ok"))
    if fetch["outcome"] != "ok":
        conn.commit()
        print(f"[snapshot] 주장 #{claim['id']}: 근거를 가져오지 못해 기준 해시 유지 — {fetch['error']}")
        conn.close()
        return 1 if fetch["outcome"] == "dead" else 3
    set_baseline(conn, claim["id"], fetch, at)
    # 재기준은 새 본문을 명시적으로 수용하는 행위다. 단, 철회·정정 상태는 지우지 않는다.
    if claim["status"] not in ("retracted", "corrected"):
        expired = at.date() > parse_date(claim["valid_until"], "valid_until")
        conn.execute("UPDATE claims SET status = ?, updated_at = ? WHERE id = ?",
                     ("expired" if expired else "ok", fmt_dt(at), claim["id"]))
    conn.commit()
    print(f"[snapshot] 주장 #{claim['id']} 기준 해시 재설정: {fetch['norm_hash'][:16]}… ({fetch['source']})")
    conn.close()
    return 0


def cmd_check(args):
    at = parse_now(args.now)
    conn = connect(args.db)
    if args.id is not None:
        targets = [get_claim(conn, args.id)]
    else:
        targets = conn.execute("SELECT * FROM claims ORDER BY id").fetchall()
        if args.report is not None:
            targets = [t for t in targets if t["report"] == args.report]
        if args.due:
            targets = [t for t in targets if due_for_check(t, at)]
    if not targets:
        conn.close()
        raise UsageError("검사 대상 주장이 없음 (등록된 주장이 없거나 필터에 맞는 주장이 없음)")

    outcomes = []
    for claim in targets:
        out = check_claim(conn, claim, at, timeout=args.timeout,
                          hunter_path=args.hunter_path, hunter_mock=args.hunter_mock_file,
                          do_retraction=not args.no_retraction)
        outcomes.append(out)
        fresh = get_claim(conn, claim["id"])
        marks = ", ".join(f"{r['check_type']}={r['result']}" for r in out["results"])
        print(f"[check] #{claim['id']} [{STATUS_LABEL.get(out['status'], out['status'])}] "
              f"{fresh['claim_text'][:40]} — {marks}")
        for r in out["results"]:
            if r["result"] in WARNING_RESULTS or r["result"] == "inconclusive":
                print(f"    ⚠ {r['check_type']}: {r['detail']}")

    warn = [o for o in outcomes if o["status"] in WARNING_STATUSES]
    incon = [o for o in outcomes if o["status"] == "inconclusive"]
    print(f"[check] 완료: 검사 {len(outcomes)}건 — 경고 {len(warn)}건, 판정불가 {len(incon)}건,"
          f" 정상 {len(outcomes) - len(warn) - len(incon)}건")
    if warn:
        print("[check] 경고 있는 주장을 인용하는 보고서는 warnings 명령으로 확인하라.")
    conn.close()
    if warn:
        return 1
    if incon:
        return 3
    return 0


def build_warnings(conn, at):
    rows = conn.execute("SELECT * FROM claims ORDER BY report, id").fetchall()
    affected = {}   # report -> [{claim, reasons}]
    inconclusive = []
    for r in rows:
        reasons = claim_reasons(conn, r, at)
        if reasons:
            affected.setdefault(r["report"] or "(보고서 미지정)", []).append(
                {"claim": claim_dict(r), "reasons": reasons})
        elif is_inconclusive(conn, r):
            inconclusive.append({"claim": claim_dict(r),
                                 "detail": "마지막 검사에서 판정불가 항목이 있음 (네트워크 실패 등) — 재검사 필요"})
    return affected, inconclusive


def cmd_warnings(args):
    at = parse_now(args.now)
    conn = connect(args.db)
    affected, inconclusive = build_warnings(conn, at)
    total_claims = sum(len(v) for v in affected.values())

    if args.format == "json":
        payload = {
            "tool": TOOL_NAME, "version": VERSION, "generated_at": fmt_dt(at),
            "affected_reports": [
                {"report": rep, "claims": [
                    {"claim_id": it["claim"]["id"], "claim_text": it["claim"]["claim_text"],
                     "status": it["claim"]["status"], "reasons": it["reasons"]}
                    for it in items]}
                for rep, items in affected.items()],
            "inconclusive_claims": [
                {"claim_id": it["claim"]["id"], "claim_text": it["claim"]["claim_text"],
                 "report": it["claim"]["report"], "detail": it["detail"]}
                for it in inconclusive],
        }
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        lines = []
        lines.append("# 영향받는 보고서 경고 목록 (Claim Watchtower)")
        lines.append("")
        lines.append(f"- 생성: {fmt_dt(at)}")
        lines.append(f"- 경고 보고서: {len(affected)}건 / 경고 주장: {total_claims}건 / 판정불가 주장: {len(inconclusive)}건")
        lines.append("- 경고 사유: 만료·근거 변경·링크 사망·철회·정정. 아래 보고서를 인용·배포하기 전에 해당 주장을 재검토하라.")
        lines.append("")
        if not affected:
            lines.append("경고 없음 — 만료·변경·사망·철회된 주장을 인용하는 보고서가 없다.")
            lines.append("")
        for rep, items in affected.items():
            lines.append(f"## ⚠ 보고서: {rep}")
            lines.append("")
            lines.append("| 주장 ID | 주장 | 상태 | 사유 |")
            lines.append("|---|---|---|---|")
            for it in items:
                c = it["claim"]
                reason_txt = "; ".join(
                    f"{STATUS_LABEL.get(x['result'], x['result'])}: {x['detail']}" for x in it["reasons"])
                lines.append(f"| #{c['id']} | {c['claim_text'].replace('|', chr(92)+'|')} "
                             f"| {c['status_label']} | {reason_txt.replace('|', chr(92)+'|')} |")
            lines.append("")
        if inconclusive:
            lines.append("## 확인 필요 (판정불가)")
            lines.append("")
            lines.append("경고로 확정할 수 없으나 마지막 검사에서 판정불가가 있었던 주장이다. 네트워크 복구 후 재검사하라.")
            lines.append("")
            for it in inconclusive:
                c = it["claim"]
                lines.append(f"- #{c['id']} [{c['report'] or '(보고서 미지정)'}] {c['claim_text']} — {it['detail']}")
            lines.append("")
        text = "\n".join(lines)

    if args.output:
        try:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
        except OSError as e:
            raise UsageError(f"경고 목록 출력 실패: {args.output} ({e})")
        print(f"[warnings] 경고 목록 저장: {args.output} (경고 보고서 {len(affected)}건, 경고 주장 {total_claims}건)")
    else:
        print(text)
    conn.close()
    if affected:
        return 1
    if inconclusive:
        return 3
    return 0


def cmd_capsule(args):
    at = parse_now(args.now)
    conn = connect(args.db)
    if args.id is not None:
        claims = [get_claim(conn, args.id)]
        scope = f"주장 #{args.id}"
    elif args.report is not None:
        claims = conn.execute("SELECT * FROM claims WHERE report = ? ORDER BY id",
                              (args.report,)).fetchall()
        scope = f"보고서 '{args.report}'"
        if not claims:
            raise UsageError(f"보고서 '{args.report}'에 등록된 주장이 없음")
    else:
        claims = conn.execute("SELECT * FROM claims ORDER BY id").fetchall()
        scope = "전체 레지스트리"
        if not claims:
            raise UsageError("캡슐에 봉인할 주장이 없음 (등록된 주장 없음)")

    payload = build_capsule_payload(conn, claims, at, scope)
    sealed = seal_capsule(payload)
    out_base = Path(args.output) if args.output else Path(f"capsule-{at.strftime('%Y%m%d-%H%M%S')}")
    written = []
    try:
        if args.format in ("json", "both"):
            p = out_base if out_base.suffix == ".json" else out_base.with_suffix(".json")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(sealed, ensure_ascii=False, indent=2), encoding="utf-8")
            written.append(str(p))
        if args.format in ("md", "both"):
            p = out_base if out_base.suffix == ".md" else out_base.with_suffix(".md")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(render_capsule_md(sealed), encoding="utf-8")
            written.append(str(p))
    except OSError as e:
        raise UsageError(f"캡슐 출력 실패: {e}")
    print(f"[capsule] 재현성 캡슐 봉인 완료: 주장 {len(claims)}건 ({scope})")
    print(f"  capsule_hash: {sealed['capsule_hash']}")
    for w in written:
        print(f"  저장: {w}")
    conn.close()
    return 0


def cmd_verify_capsule(args):
    p = Path(args.capsule)
    if not p.is_file():
        raise UsageError(f"캡슐 파일 없음: {p}")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise UsageError(f"캡슐 파일 오류 (JSON 캡슐 필요): {p} ({e})")
    ok, expected, recorded, reason = verify_capsule_data(data)
    if ok:
        print(f"[verify-capsule] 무결: {p} — {reason} ({recorded[:16]}…)")
        return 0
    print(f"[verify-capsule] 변조 의심: {p} — {reason}")
    if expected and recorded:
        print(f"  기록 해시: {recorded}")
        print(f"  재계산 해시: {expected}")
    return 1


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(prog="watchtower.py",
                                 description="Claim Watchtower — 주장 유효성 감시·재현성 캡슐 도구")
    ap.add_argument("--db", default=str(DEFAULT_DB),
                    help=f"SQLite 레지스트리 경로 (기본: {DEFAULT_DB})")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="레지스트리 초기화")

    p = sub.add_parser("register", help="주장 등록 (+ 근거 스냅샷 해시 저장)")
    p.add_argument("--claim", required=True, help="주장 본문")
    p.add_argument("--url", help="근거 URL (http/https/file)")
    p.add_argument("--evidence-file", help="로컬 근거 파일 경로 (URL 대신/함께 기록)")
    p.add_argument("--doi", help="근거 논문 DOI (철회 검사 대상)")
    p.add_argument("--volatility", default="중", help="변동성 등급: 고/중/저 (기본 중)")
    p.add_argument("--report", default="", help="소속 보고서 이름")
    p.add_argument("--valid-days", type=int, help="유효기간(일). 미지정 시 변동성 기본값")
    p.add_argument("--valid-until", help="유효기간 종료일 YYYY-MM-DD")
    p.add_argument("--no-snapshot", action="store_true", help="등록 시 스냅샷을 찍지 않음")
    p.add_argument("--timeout", type=float, default=10.0, help="근거 가져오기 타임아웃(초)")
    p.add_argument("--now", help="기준 시각 오버라이드 (테스트용, YYYY-MM-DD)")
    p.add_argument("--json", action="store_true", help="등록 결과를 JSON으로도 출력")

    p = sub.add_parser("list", help="등록 주장 목록")
    p.add_argument("--report", help="보고서로 필터")
    p.add_argument("--status", help="상태로 필터 (ok/changed/expired/dead/retracted/corrected/inconclusive)")
    p.add_argument("--now", help="기준 시각 오버라이드")
    p.add_argument("--json", action="store_true", help="JSON 출력")

    p = sub.add_parser("show", help="주장 1건 상세")
    p.add_argument("id", help="주장 ID")
    p.add_argument("--json", action="store_true", help="JSON 출력")

    p = sub.add_parser("snapshot", help="근거 재취득 + 기준 해시 재설정")
    p.add_argument("id", help="주장 ID")
    p.add_argument("--timeout", type=float, default=10.0)
    p.add_argument("--now", help="기준 시각 오버라이드")

    p = sub.add_parser("check", help="재검증 (해시·링크·만료·철회)")
    p.add_argument("id", nargs="?", help="주장 ID (생략 시 전체 검사)")
    p.add_argument("--report", help="보고서 단위 검사")
    p.add_argument("--due", action="store_true", help="재검증 권장 간격이 지난 주장만 검사")
    p.add_argument("--no-retraction", action="store_true", help="철회 검사 건너뜀")
    p.add_argument("--hunter-path", help="hunter.py 경로 (기본: ../hunter/hunter.py)")
    p.add_argument("--hunter-mock-file", help="hunter 철회 검사 모킹 파일 (테스트용)")
    p.add_argument("--timeout", type=float, default=10.0)
    p.add_argument("--now", help="기준 시각 오버라이드")

    p = sub.add_parser("warnings", help="영향받는 보고서 경고 목록")
    p.add_argument("--output", "-o", help="출력 파일 (기본: 표준출력)")
    p.add_argument("--format", choices=["md", "json"], default="md")
    p.add_argument("--now", help="기준 시각 오버라이드")

    p = sub.add_parser("capsule", help="재현성 캡슐 생성 (봉인)")
    p.add_argument("id", nargs="?", help="주장 ID (생략 시 --report 또는 전체)")
    p.add_argument("--report", help="보고서 단위 캡슐")
    p.add_argument("--output", "-o", help="출력 경로 (확장자는 형식에 맞게 조정)")
    p.add_argument("--format", choices=["json", "md", "both"], default="both")
    p.add_argument("--now", help="기준 시각 오버라이드")

    p = sub.add_parser("verify-capsule", help="캡슐 봉인 해시 검증 (변조 탐지)")
    p.add_argument("capsule", help="JSON 캡슐 파일")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "init":
            return cmd_init(args)
        if args.cmd == "register":
            return cmd_register(args)
        if args.cmd == "list":
            return cmd_list(args)
        if args.cmd == "show":
            return cmd_show(args)
        if args.cmd == "snapshot":
            return cmd_snapshot(args)
        if args.cmd == "check":
            return cmd_check(args)
        if args.cmd == "warnings":
            return cmd_warnings(args)
        if args.cmd == "capsule":
            return cmd_capsule(args)
        if args.cmd == "verify-capsule":
            return cmd_verify_capsule(args)
    except UsageError as e:
        eprint(f"[{args.cmd}] 오류: {e}")
        return 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
