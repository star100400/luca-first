#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Falsification Hunter (반증 헌터) — 루루 크루 정보탐색부.

주장을 "틀렸다고 증명하려" 시도하는 반증 중심 검증 도구.
확인 편향을 막기 위해 헌터는 원 결론·보고서 본문을 보지 않고
주장 + 사전 등록된 반증 조건 + 반증 쿼리만 받아 탐색한다 (블라인드 원칙).

서브커맨드:
  hunt-plan         주장 목록(마크다운/JSON) → 헌터 임무 파일(JSON)
  retraction-check  DOI·제목의 철회·정정 여부 조회 (Crossref + OpenAlex)
  survival-report   헌터 탐색 결과(JSON들) → 생존 보고서(마크다운)

종료 코드 (검수 게이트):
  hunt-plan:        0=임무 생성 성공, 1=유효한 주장 없음(빈 목록), 2=사용법/파일 오류(깨진 입력)
  retraction-check: 0=철회·정정 없음, 1=철회·정정 발견, 2=사용법 오류, 3=네트워크 실패/미발견(판정불가)
  survival-report:  0=전 주장 생존, 1=반박된 주장 있음, 2=사용법/파일 오류, 3=반박은 없으나 판정불가 있음

의존성: Python 3 표준 라이브러리 + requests (없으면 urllib로 자동 폴백).
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

try:
    import requests  # type: ignore
    HAS_REQUESTS = True
except Exception:  # pragma: no cover
    requests = None
    HAS_REQUESTS = False

import urllib.request
import urllib.error
import urllib.parse

KST = timezone(timedelta(hours=9))
VERSION = "1.0.0"

QUERY_TYPES = ["negation", "alternative", "base_rate", "retraction", "replication_failure"]
QUERY_LABELS = {
    "negation": "부정",
    "alternative": "대안 가설",
    "base_rate": "기저율",
    "retraction": "철회·정정",
    "replication_failure": "재현 실패",
}

# 헌터 3인 역할 분리 (HUNTER_PROTOCOL.md 참조)
# 카엘(대장·반증 설계) / 세라(추적·철회) / 바인(대안 가설·기저율), 최종 판정: 부서장 가온
HUNTER_ROLES = {
    "negation": "카엘(반증 설계)",
    "alternative": "바인(대안 가설·기저율)",
    "base_rate": "바인(대안 가설·기저율)",
    "retraction": "세라(추적·철회)",
    "replication_failure": "세라(추적·철회)",
}

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'\]\}>]+", re.IGNORECASE)


def clean_doi(raw):
    """DOI 끝의 문장 부호·짝 없는 닫는 괄호를 제거한다 (괄호 포함 DOI 보호)."""
    d = raw.strip()
    while d and d[-1] in ".,;":
        d = d[:-1]
    while d.endswith(")") and d.count(")") > d.count("("):
        d = d[:-1]
        while d and d[-1] in ".,;":
            d = d[:-1]
    return d


def extract_doi(text):
    m = DOI_RE.search(text or "")
    return clean_doi(m.group(0)) if m else None


def now_kst():
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")


def eprint(*a):
    print(*a, file=sys.stderr)


# ---------------------------------------------------------------------------
# 주장 파싱 (hunt-plan 입력)
# ---------------------------------------------------------------------------

class InputError(Exception):
    """깨진 입력 (종료 코드 2)."""


class EmptyClaimsError(Exception):
    """유효한 주장 없음 (종료 코드 1)."""


def _norm_claim_obj(raw, idx):
    """문자열 또는 dict를 표준 주장 dict로 정규화. 무효하면 None."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        obj = {"claim": text}
    elif isinstance(raw, dict):
        text = str(raw.get("claim") or raw.get("text") or raw.get("statement") or "").strip()
        if not text:
            return None
        obj = dict(raw)
        obj["claim"] = text
    else:
        return None
    obj.setdefault("claim_id", f"C{idx}")
    # DOI 자동 추출
    if not obj.get("doi"):
        doi = extract_doi(obj["claim"])
        if doi:
            obj["doi"] = doi
    else:
        obj["doi"] = clean_doi(str(obj["doi"]))
    return obj


def parse_claims_json(text, source="<json>"):
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise InputError(f"깨진 JSON 입력 ({source}): {e}")
    if isinstance(data, dict):
        items = data.get("claims")
        if items is None:
            # 단일 주장 dict 허용
            items = [data] if (data.get("claim") or data.get("text")) else []
        if not isinstance(items, list):
            raise InputError(f"깨진 입력 ({source}): 'claims'가 목록이 아님")
    elif isinstance(data, list):
        items = data
    else:
        raise InputError(f"깨진 입력 ({source}): 최상위 형식이 목록/객체가 아님")
    claims = []
    for i, raw in enumerate(items, 1):
        c = _norm_claim_obj(raw, i)
        if c:
            claims.append(c)
    return claims


def parse_claims_markdown(text):
    """마크다운에서 주장을 추출한다.

    규칙:
    - 목록 항목(-, *, +, 1. 등)과 '## ' 이하 제목을 주장 후보로 본다.
    - '# ' 최상위 제목(문서 제목)과 빈 줄, 코드 블록, 인용 출처 줄(> 출처:)은 제외.
    - 체크박스([ ]/[x])는 벗겨낸다.
    """
    claims = []
    in_code = False
    idx = 0
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s:
            continue
        if s.startswith("# ") or s == "#":
            continue  # 문서 제목
        candidate = None
        m = re.match(r"^[-*+]\s+(.*)$", s)
        if m:
            candidate = m.group(1).strip()
        else:
            m = re.match(r"^\d+[.)]\s+(.*)$", s)
            if m:
                candidate = m.group(1).strip()
            elif re.match(r"^#{2,6}\s+", s):
                candidate = re.sub(r"^#{2,6}\s+", "", s).strip()
        if candidate is None:
            continue
        candidate = re.sub(r"^\[[ xX]\]\s*", "", candidate).strip()
        # 너무 짧은 라벨/구분선 제외
        if len(candidate) < 4 or set(candidate) <= set("-=*_ "):
            continue
        idx += 1
        c = _norm_claim_obj(candidate, idx)
        if c:
            claims.append(c)
    return claims


def load_claims(path):
    p = Path(path)
    if not p.exists():
        raise InputError(f"입력 파일 없음: {path}")
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise InputError(f"입력 파일 읽기 실패: {path} ({e})")
    stripped = text.strip()
    if p.suffix.lower() == ".json" or stripped.startswith(("[", "{")):
        claims = parse_claims_json(text, source=str(path))
    else:
        claims = parse_claims_markdown(text)
    if not claims:
        raise EmptyClaimsError(f"유효한 주장이 없음 (빈 주장 목록): {path}")
    # claim_id 중복 방지: 재부여 (원본 id가 겹치면 접미사)
    seen = {}
    for c in claims:
        cid = str(c["claim_id"])
        if cid in seen:
            seen[cid] += 1
            c["claim_id"] = f"{cid}-{seen[cid]}"
        else:
            seen[cid] = 1
    return claims


# ---------------------------------------------------------------------------
# 반증 조건 사전 등록 + 쿼리 5종 생성
# ---------------------------------------------------------------------------

STAT_WORDS = ["%", "확률", "대부분", "흔하", "드물", "자주", "거의", "평균", "비율",
              "most", "rare", "common", "usually", "percent", "rate"]
CAUSAL_WORDS = ["때문", "효과", "유발", "원인", "늘린", "줄인", "높인", "낮춘",
                "cause", "effect", "leads to", "increases", "reduces"]
REPL_WORDS = ["실험", "연구", "효과", "시험", "임상", "experiment", "study", "trial", "effect"]
PAPER_WORDS = ["논문", "연구에 따르면", "발표", "저널", "paper", "journal", "doi"]


def detect_claim_type(claim):
    low = claim.lower()
    types = []
    if any(w in low for w in STAT_WORDS):
        types.append("statistical")
    if any(w in low for w in CAUSAL_WORDS):
        types.append("causal")
    if any(w in low for w in REPL_WORDS):
        types.append("replication_sensitive")
    if any(w in low for w in PAPER_WORDS) or DOI_RE.search(claim):
        types.append("paper_based")
    return types or ["general"]


def core_phrase(claim, max_len=60):
    """쿼리에 넣을 핵심 구: 따옴표 안 구를 우선, 없으면 앞부분 (DOI 표기는 제거)."""
    m = re.search(r"[\"“「『]([^\"”」』]{2,60})[\"”」』]", claim)
    if m:
        return m.group(1).strip()
    text = DOI_RE.sub("", claim)
    text = re.sub(r"\(?\s*DOI\s*:\s*\)?", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip().strip("()")
    text = re.sub(r"(이다|입니다|한다|된다|했다)\.?$", "", text)
    return text[:max_len].strip()


def falsification_condition(claim, types):
    core = core_phrase(claim, 40)
    base = f"「{core}」 주장이 틀렸다면, 다음 중 하나 이상의 증거가 존재해야 한다: "
    parts = []
    if "paper_based" in types:
        parts.append("근거 논문의 철회(retraction)·정정(correction) 기록, 또는 해당 DOI/논문이 실재하지 않는다는 확인")
    if "replication_sensitive" in types or "causal" in types:
        parts.append("독립 재현 연구의 실패 보고(효과 없음/역효과), 또는 인과 방향을 뒤집는 통제 연구")
    if "statistical" in types:
        parts.append("주장이 전제하는 비율과 모순되는 기저율(base rate) 통계, 또는 표본 선택 편향을 보여주는 자료")
    if "causal" in types:
        parts.append("같은 현상을 더 잘 설명하는 대안 가설(교란 변수·역인과·우연)의 실증 자료")
    parts.append("주장과 정면으로 모순되는 1차 출처(공식 통계·원자료·반박 논문)")
    return base + "; ".join(parts) + ". 사전 등록: 탐색 시작 전에 이 조건을 고정하며, 결과에 맞춰 조건을 바꾸지 않는다."


def build_queries(claim_obj):
    claim = claim_obj["claim"]
    core = core_phrase(claim)
    doi = claim_obj.get("doi") or ""
    title = str(claim_obj.get("title") or "").strip()
    q = {}
    q["negation"] = f'"{core}" 반박 OR 비판 OR "사실이 아니다" OR debunked OR "no evidence" OR refuted'
    q["alternative"] = f'"{core}" 대안 설명 OR 교란 변수 OR "alternative explanation" OR confounding OR "reverse causation"'
    q["base_rate"] = f'"{core}" 기저율 OR 발생률 OR 통계 OR "base rate" OR prevalence OR "how common"'
    if doi:
        q["retraction"] = f'DOI {doi} retraction OR correction OR 철회 OR 정정 OR "expression of concern"'
    elif title:
        q["retraction"] = f'"{title}" retraction OR correction OR 철회 OR 정정'
    else:
        q["retraction"] = f'"{core}" retraction OR correction OR 철회 OR 정정 OR "expression of concern"'
    q["replication_failure"] = f'"{core}" 재현 실패 OR "replication failure" OR "failed to replicate" OR "no effect" OR 재현성'
    return q


def risk_flags(claim_obj, types):
    flags = []
    sc = claim_obj.get("source_count")
    sources = claim_obj.get("sources")
    if isinstance(sources, list) and len(sources) == 1:
        sc = 1
    if sc == 1 or claim_obj.get("single_source") is True:
        flags.append("single_source: 단일 출처 — 독립 corroboration 없이는 생존 판정 불가")
    if "statistical" in types and not claim_obj.get("base_rate"):
        flags.append("base_rate_missing: 통계 주장인데 기저율이 제시되지 않음 — 기저율 헌터(바인) 우선 배정")
    if claim_obj.get("doi"):
        flags.append("doi_present: DOI 있음 — 철회 검사(세라) 필수")
    if "paper_based" in types and not claim_obj.get("doi") and not claim_obj.get("title"):
        flags.append("paper_unidentified: 논문 기반 주장인데 DOI·제목 미상 — 실재 확인 필요")
    return flags


def build_mission(claims, source_file=""):
    missions = []
    for c in claims:
        types = detect_claim_type(c["claim"])
        queries = build_queries(c)
        missions.append({
            "claim_id": c["claim_id"],
            "claim": c["claim"],
            "claim_types": types,
            "falsification_condition": falsification_condition(c["claim"], types),
            "queries": queries,
            "query_labels": QUERY_LABELS,
            "assigned_hunters": {qt: HUNTER_ROLES[qt] for qt in QUERY_TYPES},
            "risk_flags": risk_flags(c, types),
            "metadata": {k: v for k, v in c.items() if k not in ("claim", "claim_id")},
            "search_scope": {
                "required_query_types": QUERY_TYPES,
                "min_query_types_for_survival": 4,
                "min_total_searched_for_survival": 10,
                "note": "헌터는 쿼리별 탐색 건수(searched_count)와 결과(findings)를 반드시 기록한다. 탐색 범위 미달 시 생존 판정 불가.",
            },
            "blind_packet_note": "헌터에게 전달할 것은 claim + falsification_condition + queries 뿐이다. 원 결론·보고서 본문은 전달 금지 (블라인드 원칙).",
        })
    return {
        "tool": "falsification-hunter",
        "version": VERSION,
        "kind": "hunter_mission",
        "created_at": now_kst(),
        "source_file": source_file,
        "claim_count": len(missions),
        "missions": missions,
        "result_schema_hint": {
            "claim_id": "임무의 claim_id",
            "attempts": [{"query_type": "negation|alternative|base_rate|retraction|replication_failure",
                          "query": "실제 사용한 쿼리", "searched_count": 0,
                          "supporting_hits": 0, "refuting_hits": 0,
                          "findings": "발견 요약", "evidence_urls": ["https://..."]}],
            "retraction": {"checked": True, "retracted": False, "corrected": False, "detail": ""},
            "base_rate_check": {"checked": True, "actual_base_rate": "", "contradicts": False, "detail": ""},
            "replication_check": {"checked": True, "successful": 0, "failed": 0, "detail": ""},
            "source_corroboration": {"independent_sources": 0, "detail": ""},
            "network_failures": ["실패한 조회 설명"],
        },
    }


# ---------------------------------------------------------------------------
# 철회·정정 검사 (Crossref + OpenAlex)
# ---------------------------------------------------------------------------

CROSSREF_BASE = "https://api.crossref.org/works/"
OPENALEX_DOI_BASE = "https://api.openalex.org/works/doi:"
OPENALEX_SEARCH_BASE = "https://api.openalex.org/works?search="
CROSSREF_SEARCH_BASE = "https://api.crossref.org/works?query.bibliographic="
UA = "LuluCrew-FalsificationHunter/1.0 (mailto:2026star1004@gmail.com)"


class NetworkFailure(Exception):
    pass


def http_get_json(url, timeout=15):
    """JSON GET. 실패 시 NetworkFailure. 404는 (None, 404) 반환."""
    if HAS_REQUESTS:
        try:
            r = requests.get(url, timeout=timeout, headers={"User-Agent": UA, "Accept": "application/json"})
        except Exception as e:
            raise NetworkFailure(f"요청 실패: {url} ({type(e).__name__}: {e})")
        if r.status_code == 404:
            return None, 404
        if r.status_code >= 400:
            raise NetworkFailure(f"HTTP {r.status_code}: {url}")
        try:
            return r.json(), r.status_code
        except Exception as e:
            raise NetworkFailure(f"JSON 파싱 실패: {url} ({e})")
    # urllib 폴백
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return json.loads(body), resp.status
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None, 404
        raise NetworkFailure(f"HTTP {e.code}: {url}")
    except Exception as e:
        raise NetworkFailure(f"요청 실패: {url} ({type(e).__name__}: {e})")


def parse_crossref(msg):
    """Crossref message → 철회/정정 판정 dict."""
    out = {"found": bool(msg), "retracted": False, "corrected": False, "detail": ""}
    if not msg:
        return out
    details = []
    # update-to / updated-by: 철회·정정 공지로의 연결
    for key in ("update-to", "updated-by"):
        for u in msg.get(key) or []:
            utype = str(u.get("type", "")).lower()
            if "retract" in utype:
                out["retracted"] = True
                details.append(f"Crossref {key}: retraction ({u.get('DOI', '')})")
            elif any(k in utype for k in ("correction", "erratum", "corrigendum", "addendum")):
                out["corrected"] = True
                details.append(f"Crossref {key}: {utype} ({u.get('DOI', '')})")
            elif "concern" in utype:
                out["corrected"] = True
                details.append(f"Crossref {key}: expression of concern ({u.get('DOI', '')})")
    rel = msg.get("relation") or {}
    for rkey, rvals in rel.items():
        lk = rkey.lower()
        if "retract" in lk:
            out["retracted"] = True
            details.append(f"Crossref relation: {rkey}")
        elif any(k in lk for k in ("correct", "erratum", "corrigendum")):
            out["corrected"] = True
            details.append(f"Crossref relation: {rkey}")
    wtype = str(msg.get("type", "")).lower()
    if wtype == "retraction":
        out["retracted"] = True
        details.append("Crossref type=retraction (이 레코드 자체가 철회 공지)")
    title = (msg.get("title") or [""])[0]
    if title:
        out["title"] = title
    out["detail"] = "; ".join(details)
    return out


def parse_openalex(work):
    out = {"found": bool(work), "retracted": False, "corrected": False, "detail": ""}
    if not work:
        return out
    if work.get("is_retracted") is True:
        out["retracted"] = True
        out["detail"] = "OpenAlex is_retracted=true"
    if work.get("title"):
        out["title"] = work["title"]
    if work.get("doi"):
        out["doi"] = work["doi"]
    return out


def check_retraction(doi=None, title=None, timeout=15, mock=None):
    """철회·정정 검사. 반환 dict의 verdict: clean|retracted|corrected|not_found|network_error.

    mock: {"crossref": <message dict|None>, "openalex": <work dict|None>,
           "network_error": bool} — 테스트 재현용. mock이 있으면 네트워크를 타지 않는다.
    """
    result = {"doi": doi, "title_query": title, "checked_at": now_kst(),
              "crossref": None, "openalex": None, "verdict": None, "detail": ""}
    if not doi and not title:
        raise InputError("--doi 또는 --title 중 하나는 필수")
    if mock is not None:
        if mock.get("network_error"):
            result["verdict"] = "network_error"
            result["detail"] = "네트워크 실패 (모킹): Crossref/OpenAlex 조회 불가 — 판정불가로 처리"
            return result
        cr = parse_crossref(mock.get("crossref"))
        oa = parse_openalex(mock.get("openalex"))
        result["crossref"], result["openalex"] = cr, oa
        return _combine_retraction(result, cr, oa)

    errors = []
    cr = oa = None
    try:
        if doi:
            data, status = http_get_json(CROSSREF_BASE + urllib.parse.quote(doi, safe=""), timeout)
            cr = parse_crossref((data or {}).get("message")) if status != 404 else parse_crossref(None)
        else:
            data, status = http_get_json(CROSSREF_SEARCH_BASE + urllib.parse.quote(title) + "&rows=3", timeout)
            items = ((data or {}).get("message") or {}).get("items") or []
            cr = parse_crossref(items[0]) if items else parse_crossref(None)
            if items:
                cr["matched_doi"] = items[0].get("DOI", "")
    except NetworkFailure as e:
        errors.append(f"Crossref: {e}")
    try:
        if doi:
            data, status = http_get_json(OPENALEX_DOI_BASE + urllib.parse.quote(doi, safe=""), timeout)
            oa = parse_openalex(data) if status != 404 else parse_openalex(None)
        else:
            data, status = http_get_json(OPENALEX_SEARCH_BASE + urllib.parse.quote(title) + "&per-page=3", timeout)
            results = (data or {}).get("results") or []
            oa = parse_openalex(results[0]) if results else parse_openalex(None)
    except NetworkFailure as e:
        errors.append(f"OpenAlex: {e}")

    result["crossref"], result["openalex"] = cr, oa
    if cr is None and oa is None:
        result["verdict"] = "network_error"
        result["detail"] = "네트워크 실패로 양쪽 API 모두 조회 불가 — 판정불가. " + " | ".join(errors)
        return result
    if errors:
        result["partial_errors"] = errors
    return _combine_retraction(result, cr or parse_crossref(None), oa or parse_openalex(None))


def _combine_retraction(result, cr, oa):
    if cr.get("retracted") or oa.get("retracted"):
        result["verdict"] = "retracted"
        result["detail"] = "; ".join(d for d in [cr.get("detail"), oa.get("detail")] if d) or "철회 확인"
    elif cr.get("corrected") or oa.get("corrected"):
        result["verdict"] = "corrected"
        result["detail"] = "; ".join(d for d in [cr.get("detail"), oa.get("detail")] if d) or "정정 확인"
    elif not cr.get("found") and not oa.get("found"):
        result["verdict"] = "not_found"
        result["detail"] = "Crossref·OpenAlex 양쪽에서 해당 DOI/제목을 찾지 못함 — 실재 미확인(판정불가, 지어낸 인용 의심 시 헌터가 추가 확인)"
    else:
        result["verdict"] = "clean"
        result["detail"] = "철회·정정 기록 없음"
    return result


# ---------------------------------------------------------------------------
# 생존 판정 엔진 (survival-report)
# ---------------------------------------------------------------------------

VERDICTS = {"survived": "생존", "refuted": "반박됨", "inconclusive": "판정불가"}


def _int(v, default=0):
    try:
        return int(v)
    except Exception:
        return default


def decide_verdict(res, mission=None):
    """헌터 결과 1건 → (verdict_key, reasons[list], scope dict).

    반박됨(하드 반증 중 하나라도):
      - 철회 확인 / 주장을 무너뜨리는 정정
      - 지어냄: 실재 미확인(not_found) + 3종 이상 쿼리에서 지지 증거 0
      - 재현 실패 2건 이상 + 성공 재현 0
      - 기저율이 주장 전제와 모순 (contradicts=true)
      - 독립 반박 증거(refuting_hits 합) 2건 이상
    생존: 쿼리 4종 이상 커버 + 총 탐색 10건 이상 + 하드 반증 없음
          + (지지 증거 존재 또는 반박 0) + 단일출처 미확인 아님
    그 외: 판정불가 (탐색 부족·네트워크 실패·단일출처·증거 충돌)
    """
    reasons = []
    attempts = res.get("attempts") or []
    covered = sorted({a.get("query_type") for a in attempts if a.get("query_type") in QUERY_TYPES})
    total_searched = sum(_int(a.get("searched_count")) for a in attempts)
    supporting = sum(_int(a.get("supporting_hits")) for a in attempts)
    refuting = sum(_int(a.get("refuting_hits")) for a in attempts)
    scope = {"covered_query_types": covered, "covered_count": len(covered),
             "total_searched": total_searched, "supporting_hits": supporting,
             "refuting_hits": refuting, "attempt_count": len(attempts)}

    retr = res.get("retraction") or {}
    base = res.get("base_rate_check") or {}
    repl = res.get("replication_check") or {}
    corro = res.get("source_corroboration") or {}
    net_fails = res.get("network_failures") or []
    meta = (mission or {}).get("metadata") or {}
    flags = (mission or {}).get("risk_flags") or []
    single_source = (corro.get("independent_sources") is not None and _int(corro.get("independent_sources")) <= 1
                     and (meta.get("source_count") == 1 or any("single_source" in f for f in flags)
                          or corro.get("single_source") is True))

    # --- 하드 반증 ---
    if retr.get("retracted"):
        return "refuted", [f"근거 논문 철회 확인: {retr.get('detail', '')}".strip()], scope
    if retr.get("corrected") and retr.get("undermines_claim"):
        return "refuted", [f"주장을 무너뜨리는 정정 확인: {retr.get('detail', '')}".strip()], scope
    if repl.get("checked") and _int(repl.get("failed")) >= 2 and _int(repl.get("successful")) == 0:
        return "refuted", [f"재현 실패 {_int(repl.get('failed'))}건, 성공 재현 0건: {repl.get('detail', '')}".strip()], scope
    if base.get("checked") and base.get("contradicts"):
        return "refuted", [f"기저율 모순: 주장 전제와 실제 기저율({base.get('actual_base_rate', '미상')})이 모순 — {base.get('detail', '')}".strip()], scope
    not_found = bool(retr.get("not_found")) or str(retr.get("verdict", "")) == "not_found" or bool(res.get("fabrication_evidence"))
    if not_found and len(covered) >= 3 and supporting == 0:
        return "refuted", ["지어낸 주장으로 판정: 인용 실재 미확인 + 3종 이상 반증 쿼리에서 지지 증거 0건"], scope
    if refuting >= 2:
        return "refuted", [f"독립 반박 증거 {refuting}건 확인"], scope

    # --- 판정불가 조건 ---
    if net_fails and (len(covered) < 4 or total_searched == 0):
        reasons.append(f"네트워크 실패로 탐색 미완성: {'; '.join(str(x) for x in net_fails)}")
        return "inconclusive", reasons, scope
    if len(covered) < 3 or total_searched == 0:
        reasons.append(f"탐색 범위 부족: 쿼리 {len(covered)}종/총 탐색 {total_searched}건 — 반증 시도가 부족해 생존 선언 불가")
        return "inconclusive", reasons, scope
    if single_source and supporting == 0:
        reasons.append("단일 출처 주장: 독립 corroboration이 확인되지 않아 생존 선언 불가 (반박 증거도 없음)")
        return "inconclusive", reasons, scope
    if refuting == 1 and supporting == 0:
        reasons.append("반박 증거 1건만 존재: 단독으로는 반박 확정 불가, 지지 증거도 없어 판정불가")
        return "inconclusive", reasons, scope
    if retr.get("corrected") and not retr.get("undermines_claim"):
        reasons.append(f"정정 기록 존재(주장 영향 미확인): {retr.get('detail', '')} — 부서장 확인 필요")
        return "inconclusive", reasons, scope

    # --- 생존 ---
    if len(covered) >= 4 and total_searched >= 10:
        reasons.append(f"반증 쿼리 {len(covered)}종, 총 {total_searched}건 탐색에도 하드 반증 없음 (지지 {supporting}건 / 반박 {refuting}건)")
        return "survived", reasons, scope
    reasons.append(f"탐색 범위 미달(쿼리 {len(covered)}종, 총 {total_searched}건): 생존 기준(4종·10건) 미충족")
    return "inconclusive", reasons, scope


def load_results(paths):
    """결과 파일들을 읽어 결과 dict 목록으로. 깨진 파일은 InputError."""
    results = []
    for path in paths:
        p = Path(path)
        if not p.exists():
            raise InputError(f"결과 파일 없음: {path}")
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise InputError(f"깨진 결과 파일: {path} ({e})")
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            items = data["results"]
        elif isinstance(data, list):
            items = data
        elif isinstance(data, dict) and (data.get("claim_id") or data.get("claim")):
            items = [data]
        else:
            raise InputError(f"깨진 결과 파일: {path} (results 목록 또는 단일 결과 객체 필요)")
        for it in items:
            if not isinstance(it, dict):
                raise InputError(f"깨진 결과 파일: {path} (결과 항목이 객체가 아님)")
            it = dict(it)
            it["_source_file"] = str(path)
            results.append(it)
    if not results:
        raise EmptyClaimsError("헌터 결과가 없음 (빈 결과 목록)")
    return results


def build_survival_report(results, missions_by_id=None):
    missions_by_id = missions_by_id or {}
    lines = []
    lines.append("# 생존 보고서 (Falsification Hunter)")
    lines.append("")
    lines.append(f"- 생성: {now_kst()}")
    lines.append(f"- 도구: falsification-hunter v{VERSION}")
    lines.append("- 원칙: 헌터는 원 결론을 보지 않고 주장+반증 조건만 받아 탐색했다 (블라인드). 최종 판정은 부서장 가온이 확정한다.")
    lines.append("")
    verdicts = []
    per_claim = []
    for res in results:
        cid = str(res.get("claim_id") or "?")
        mission = missions_by_id.get(cid)
        verdict, reasons, scope = decide_verdict(res, mission)
        verdicts.append(verdict)
        per_claim.append((res, mission, verdict, reasons, scope))

    counts = {k: verdicts.count(k) for k in VERDICTS}
    lines.append("## 요약")
    lines.append("")
    lines.append(f"- 총 주장: {len(results)}건 — 생존 {counts['survived']} / 반박됨 {counts['refuted']} / 판정불가 {counts['inconclusive']}")
    if counts["refuted"]:
        lines.append("- 게이트 판정: **반박된 주장 있음 (종료 코드 1)** — 해당 주장은 보고서에서 제거하거나 수정해야 한다.")
    elif counts["inconclusive"]:
        lines.append("- 게이트 판정: **판정불가 있음 (종료 코드 3)** — 추가 탐색 전까지 해당 주장은 미확정으로 취급한다.")
    else:
        lines.append("- 게이트 판정: **전 주장 생존 (종료 코드 0)**")
    lines.append("")
    lines.append("| 주장 ID | 판정 | 탐색 범위 | 사유 |")
    lines.append("|---|---|---|---|")
    for res, mission, verdict, reasons, scope in per_claim:
        cid = str(res.get("claim_id") or "?")
        scope_txt = f"쿼리 {scope['covered_count']}종·탐색 {scope['total_searched']}건·지지 {scope['supporting_hits']}·반박 {scope['refuting_hits']}"
        reason_txt = reasons[0].replace("|", "\\|") if reasons else ""
        lines.append(f"| {cid} | {VERDICTS[verdict]} | {scope_txt} | {reason_txt} |")
    lines.append("")

    for res, mission, verdict, reasons, scope in per_claim:
        cid = str(res.get("claim_id") or "?")
        claim_text = res.get("claim") or (mission or {}).get("claim") or "(주장 본문 없음)"
        lines.append(f"## {cid}. {claim_text}")
        lines.append("")
        lines.append(f"- **판정: {VERDICTS[verdict]}**")
        for r in reasons:
            lines.append(f"- 판정 사유: {r}")
        if mission:
            lines.append(f"- 사전 등록 반증 조건: {mission.get('falsification_condition', '')}")
            if mission.get("risk_flags"):
                lines.append(f"- 사전 위험 플래그: {'; '.join(mission['risk_flags'])}")
        lines.append(f"- 탐색 범위: 쿼리 {scope['covered_count']}종({', '.join(QUERY_LABELS.get(c, c) for c in scope['covered_query_types']) or '없음'}), 총 탐색 {scope['total_searched']}건, 지지 {scope['supporting_hits']}건, 반박 {scope['refuting_hits']}건")
        lines.append("")
        lines.append("### 반증 시도 로그")
        lines.append("")
        attempts = res.get("attempts") or []
        if not attempts:
            lines.append("- (시도 로그 없음 — 탐색 미실시)")
        for a in attempts:
            qt = a.get("query_type", "?")
            label = QUERY_LABELS.get(qt, qt)
            lines.append(f"- [{label}] 쿼리: `{a.get('query', '')}` — 탐색 {_int(a.get('searched_count'))}건, 지지 {_int(a.get('supporting_hits'))}건, 반박 {_int(a.get('refuting_hits'))}건")
            if a.get("findings"):
                lines.append(f"  - 결과: {a['findings']}")
            for u in a.get("evidence_urls") or []:
                lines.append(f"  - 증거: {u}")
        retr = res.get("retraction") or {}
        if retr:
            lines.append(f"- [철회·정정 검사] checked={retr.get('checked')}, retracted={retr.get('retracted')}, corrected={retr.get('corrected')}, not_found={retr.get('not_found')} — {retr.get('detail', '')}")
        base = res.get("base_rate_check") or {}
        if base:
            lines.append(f"- [기저율 검사] checked={base.get('checked')}, 실제 기저율={base.get('actual_base_rate', '')}, 모순={base.get('contradicts')} — {base.get('detail', '')}")
        repl = res.get("replication_check") or {}
        if repl:
            lines.append(f"- [재현 검사] checked={repl.get('checked')}, 성공={_int(repl.get('successful'))}, 실패={_int(repl.get('failed'))} — {repl.get('detail', '')}")
        corro = res.get("source_corroboration") or {}
        if corro:
            lines.append(f"- [출처 corroboration] 독립 출처={corro.get('independent_sources')} — {corro.get('detail', '')}")
        for nf in res.get("network_failures") or []:
            lines.append(f"- [네트워크 실패] {nf}")
        lines.append("")
    lines.append("## 판정 기준")
    lines.append("")
    lines.append("- **반박됨**: 철회 확인 / 주장을 무너뜨리는 정정 / 재현 실패 2건 이상(성공 0) / 기저율 모순 / 실재 미확인+지지 0(지어냄) / 독립 반박 2건 이상 중 하나라도 해당.")
    lines.append("- **생존**: 반증 쿼리 4종 이상 + 총 탐색 10건 이상을 수행하고도 하드 반증이 없을 때만 선언한다. 탐색이 부족하면 생존이 아니라 판정불가다.")
    lines.append("- **판정불가**: 탐색 범위 부족, 네트워크 실패, 단일 출처 미확인, 증거 충돌 등 — 추가 탐색 전까지 확정 금지.")
    lines.append("- 종료 코드: 0=전 주장 생존, 1=반박됨 있음, 3=판정불가 있음(반박 없음), 2=사용법/파일 오류.")
    lines.append("")
    if counts["refuted"]:
        code = 1
    elif counts["inconclusive"]:
        code = 3
    else:
        code = 0
    return "\n".join(lines), code, counts


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_hunt_plan(args):
    try:
        claims = load_claims(args.claims)
    except EmptyClaimsError as e:
        eprint(f"[hunt-plan] 실패: {e}")
        eprint("힌트: 주장 목록에 유효한 주장이 1건 이상 있어야 임무를 만들 수 있다.")
        return 1
    except InputError as e:
        eprint(f"[hunt-plan] 입력 오류: {e}")
        return 2
    mission = build_mission(claims, source_file=str(args.claims))
    out = Path(args.output) if args.output else Path(args.claims).with_suffix(".mission.json")
    try:
        out.write_text(json.dumps(mission, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        eprint(f"[hunt-plan] 출력 실패: {e}")
        return 2
    print(f"[hunt-plan] 임무 생성 완료: 주장 {mission['claim_count']}건 → {out}")
    for m in mission["missions"]:
        flags = f" | 플래그: {'; '.join(m['risk_flags'])}" if m["risk_flags"] else ""
        print(f"  - {m['claim_id']}: {m['claim'][:60]}{flags}")
    print("다음 단계: 임무 파일에서 주장별 블라인드 패킷(claim+반증 조건+쿼리)만 헌터에게 전달하라. 원 결론 전달 금지.")
    return 0


def cmd_retraction_check(args):
    mock = None
    if args.mock_file:
        try:
            mock = json.loads(Path(args.mock_file).read_text(encoding="utf-8"))
        except Exception as e:
            eprint(f"[retraction-check] 모킹 파일 오류: {e}")
            return 2
    try:
        result = check_retraction(doi=args.doi, title=args.title, timeout=args.timeout, mock=mock)
    except InputError as e:
        eprint(f"[retraction-check] 사용법 오류: {e}")
        return 2
    print(f"[retraction-check] 판정: {result['verdict']} — {result['detail']}")
    if result.get("crossref"):
        print(f"  Crossref: found={result['crossref'].get('found')}, retracted={result['crossref'].get('retracted')}, corrected={result['crossref'].get('corrected')}")
    if result.get("openalex"):
        print(f"  OpenAlex: found={result['openalex'].get('found')}, retracted={result['openalex'].get('retracted')}")
    if args.output:
        try:
            Path(args.output).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  결과 저장: {args.output}")
        except OSError as e:
            eprint(f"[retraction-check] 출력 실패: {e}")
            return 2
    if result["verdict"] == "clean":
        return 0
    if result["verdict"] in ("retracted", "corrected"):
        return 1
    return 3  # network_error / not_found → 판정불가


def cmd_survival_report(args):
    try:
        results = load_results(args.results)
    except EmptyClaimsError as e:
        eprint(f"[survival-report] 실패: {e}")
        return 1
    except InputError as e:
        eprint(f"[survival-report] 입력 오류: {e}")
        return 2
    missions_by_id = {}
    if args.mission:
        try:
            mdata = json.loads(Path(args.mission).read_text(encoding="utf-8"))
            for m in mdata.get("missions") or []:
                missions_by_id[str(m.get("claim_id"))] = m
        except Exception as e:
            eprint(f"[survival-report] 임무 파일 오류: {e}")
            return 2
    report, code, counts = build_survival_report(results, missions_by_id)
    out = Path(args.output) if args.output else Path("survival-report.md")
    try:
        out.write_text(report, encoding="utf-8")
    except OSError as e:
        eprint(f"[survival-report] 출력 실패: {e}")
        return 2
    print(f"[survival-report] 생존 보고서 생성: 생존 {counts['survived']} / 반박됨 {counts['refuted']} / 판정불가 {counts['inconclusive']} → {out} (종료 코드 {code})")
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hunter.py", description="Falsification Hunter — 반증 중심 주장 검증 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("hunt-plan", help="주장 목록 → 헌터 임무 파일(JSON)")
    p1.add_argument("claims", help="주장 목록 파일 (.md 또는 .json)")
    p1.add_argument("--output", "-o", help="임무 파일 출력 경로 (기본: <입력>.mission.json)")

    p2 = sub.add_parser("retraction-check", help="DOI·제목 철회·정정 조회 (Crossref+OpenAlex)")
    p2.add_argument("--doi", help="조회할 DOI (예: 10.1016/S0140-6736(97)11096-0)")
    p2.add_argument("--title", help="조회할 논문 제목 (DOI 없을 때)")
    p2.add_argument("--timeout", type=float, default=15, help="요청 타임아웃(초), 기본 15")
    p2.add_argument("--mock-file", help="테스트용 모킹 응답 JSON (네트워크 미사용)")
    p2.add_argument("--output", "-o", help="결과 JSON 저장 경로")

    p3 = sub.add_parser("survival-report", help="헌터 결과(JSON들) → 생존 보고서(마크다운)")
    p3.add_argument("results", nargs="+", help="헌터 탐색 결과 JSON 파일들")
    p3.add_argument("--mission", help="hunt-plan 임무 파일 (반증 조건·플래그 병합용)")
    p3.add_argument("--output", "-o", help="보고서 출력 경로 (기본: survival-report.md)")

    args = ap.parse_args(argv)
    if args.cmd == "hunt-plan":
        return cmd_hunt_plan(args)
    if args.cmd == "retraction-check":
        return cmd_retraction_check(args)
    if args.cmd == "survival-report":
        return cmd_survival_report(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
