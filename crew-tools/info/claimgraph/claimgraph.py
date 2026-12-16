#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ClaimGraph — 보고서 주장-근거 감사 도구 (루루 크루 정보탐색부).

보고서 마크다운을 원자 주장 단위로 분해하고, 주장마다 근거 인용을 연결해
지지/부분지지/반박/언급/문맥이탈로 분류한다(규칙+휴리스틱, 확신도 병행).
주장-출처 그래프에서 단일출처 의존, 순환 인용, 출처 간 모순 쌍을 탐지하고
건강도 표가 포함된 감사 리포트(마크다운)를 생성한다.

연동:
- source_checker.py: --verify 시 URL 본문을 가져와 인용 존재를 대조한다
  (인용이 본문에 없으면 문맥이탈로 강등).
- hunter.py (반증 헌터): --hunter-export 로 헌터 hunt-plan 입력 JSON을 내보낸다.

종료 코드: 0 = 건강(치명 문제 없음), 1 = 문제 발견(반박/문맥이탈/순환/모순 또는 건강도<70),
          2 = 사용법/파일 오류
의존성: Python 3 표준 라이브러리만 (NetworkX 불필요 — 자체 그래프 구현).
"""
import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
VERSION = "1.0.0"

STANCES = ["지지", "부분지지", "반박", "언급", "문맥이탈"]
STANCE_EN = {"지지": "support", "부분지지": "partial", "반박": "refute",
             "언급": "mention", "문맥이탈": "out_of_context"}

# ---------------------------------------------------------------------------
# 텍스트 정규화·토큰화 (한국어 조사/어미 간이 제거)
# ---------------------------------------------------------------------------

STOPWORDS = {
    "그리고", "또한", "그러나", "하지만", "따라서", "즉", "및", "등", "것", "수",
    "the", "a", "an", "is", "are", "was", "were", "of", "to", "in", "on", "and",
    "or", "that", "this", "it", "for", "with", "as", "by", "at", "from", "be",
    "연구", "보고서", "결과", "경우", "대한", "통해", "위해", "관련", "따르면",
}
PARTICLES = ["에서는", "에게서", "으로부터", "으로", "에서", "에게", "한테", "까지",
             "부터", "처럼", "보다", "마다", "조차", "마저", "밖에", "이나", "라도",
             "은", "는", "이", "가", "을", "를", "에", "의", "도", "와", "과", "로",
             "만", "들", "께", "랑"]
ENDINGS = ["입니다", "합니다", "됩니다", "하였다", "했다", "한다", "된다", "이다",
           "였다", "이다", "하며", "하고", "하지", "되는", "하는", "인", "된", "할"]
NEG_MARKERS = ["않", "없", "못", "아니", "아닙", "금지", "실패", "not", "no ",
               "never", "n't", "fail", "without", "lack"]
REFUTE_CUES = ["반박", "반대", "뒤집", "모순", "refute", "refuted", "contradict",
               "debunk", "disprove", "반증", "틀렸", "잘못"]
HEDGE_CUES = ["일부", "부분적", "다만", "제한적", "경우에 따라", "할 수 있",
              "가능성", "partially", "some", "may", "might", "limited", "단,"]
MENTION_CUES = ["자주 인용", "널리 알려", "소개", "언급", "관련 연구", "참고"]
META_PREFIXES = ["본 보고서", "이 보고서", "본 문서", "이 문서", "다음과 같",
                 "아래 표", "아래 그림", "목차", "요약하면", "결론적으로 본",
                 "this report", "this document"]


def _strip_suffix(word, suffixes):
    for s in sorted(suffixes, key=len, reverse=True):
        if word.endswith(s) and len(word) > len(s) + 0:
            stem = word[: -len(s)]
            if len(stem) >= 1:
                return stem
    return word


def stem_token(w):
    w = w.strip(".,;:!?()[]{}<>\"'“”‘’「」『』«»*_-")
    if not w:
        return ""
    w = _strip_suffix(w, ENDINGS)
    w = _strip_suffix(w, PARTICLES)
    w = _strip_suffix(w, ENDINGS)
    return w


def content_tokens(text):
    """내용 토큰 집합. 부정 표지는 제외(극성은 별도 추적)."""
    t = re.sub(r"https?://\S+", " ", text)
    t = re.sub(r"10\.\d{4,9}/\S+", " ", t)
    t = re.sub(r"\[\^?[^\]]*\]", " ", t)
    t = re.sub(r"[^\w\s가-힣%]", " ", t.lower())
    out = set()
    for raw in t.split():
        tok = stem_token(raw)
        if len(tok) < 2 and not re.fullmatch(r"\d+(\.\d+)?", tok):
            continue
        if tok in STOPWORDS:
            continue
        if any(tok.startswith(n.strip()) or n.strip() in tok for n in ["않", "없"]):
            continue
        out.add(tok)
    return out


def has_negation(text):
    low = text.lower()
    return any(m in low for m in NEG_MARKERS)


def extract_numbers(text):
    """[(값(float), 단위)] 목록. 단위: %, 시간, 명, 배, mg, kg, 개, 년, 일, 분 등."""
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(%|시간|명|배|mg|kg|개|년|일|분|초|달러|원|점|건|회)?", text):
        try:
            out.append((float(m.group(1)), m.group(2) or ""))
        except ValueError:
            pass
    return out


def overlap_recall(claim_tokens, evidence_tokens):
    if not claim_tokens:
        return 0.0
    return len(claim_tokens & evidence_tokens) / len(claim_tokens)


# ---------------------------------------------------------------------------
# 마크다운 파싱: 출처 레지스트리 + 원자 주장 분해
# ---------------------------------------------------------------------------

URL_RE = re.compile(r"https?://[^\s\]\}>\"'<]+")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'\]\}>]+")
QUOTE_RES = [re.compile(r'"([^"]{4,500}?)"'), re.compile(r"“([^”]{4,500}?)”"),
             re.compile(r"「([^」]{4,500}?)」"), re.compile(r"『([^』]{4,500}?)』")]
REF_HEADING_RE = re.compile(r"^#{1,6}\s*(참고\s*문헌|출처|references?|bibliography|각주)", re.I)


def mask_code(text):
    def _blank(m):
        return "".join("\n" if ch == "\n" else " " for ch in m.group(0))
    text = re.sub(r"(?ms)^[ \t]*(```|~~~).*?(?:^[ \t]*\1[ \t]*$|\Z)", _blank, text)
    text = re.sub(r"`[^`\n]+`", _blank, text)
    return text


def _trim_url(u):
    u = u.rstrip(".,;:!?*」』”’")
    while u.endswith(")") and u.count(")") > u.count("("):
        u = u[:-1].rstrip(".,;:!?*")
    return u


def extract_quotes_in(text):
    out = []
    for rx in QUOTE_RES:
        for m in rx.finditer(text):
            q = re.sub(r"\s+", " ", m.group(1)).strip()
            if len(q) >= 4 and " " in q:
                out.append(q)
    return out


class Source:
    def __init__(self, sid, label, text="", url=None, doi=None, snippet=None, line=0):
        self.id = sid
        self.label = label
        self.text = text
        self.url = url
        self.doi = doi
        self.snippet = snippet  # 근거 본문 스니펫(인용문)
        self.line = line
        self.cites = set()  # 이 출처가 인용하는 다른 출처 id (순환 탐지용)


def parse_sources(lines):
    """참고문헌 항목·각주 정의·인라인 링크에서 출처 레지스트리를 만든다."""
    sources = []
    by_refnum = {}
    by_footnote = {}
    by_url = {}
    counter = [0]

    def new_source(label, text, line):
        counter[0] += 1
        sid = f"S{counter[0]}"
        url_m = URL_RE.search(text)
        url = _trim_url(url_m.group(0)) if url_m else None
        doi_m = DOI_RE.search(text)
        doi = doi_m.group(0).rstrip(".,;") if doi_m else None
        quotes = extract_quotes_in(text)
        snippet = quotes[0] if quotes else None
        s = Source(sid, label, text.strip(), url, doi, snippet, line)
        sources.append(s)
        if url:
            by_url[url] = s
        return s

    in_refs = False
    for i, raw in enumerate(lines, 1):
        line = raw.strip()
        if re.match(r"^#{1,6}\s", line):
            in_refs = bool(REF_HEADING_RE.match(line))
            continue
        # 각주 정의
        m = re.match(r"^\[\^([^\]]+)\]:\s*(.*)$", line)
        if m:
            s = new_source(f"[^{m.group(1)}]", m.group(2), i)
            by_footnote[m.group(1)] = s
            continue
        # 참고문헌 항목: - [1] ... / 1. ... / [1] ...
        if in_refs:
            m = re.match(r"^(?:[-*+]|\d+[.)])?\s*\[(\d+)\]\s*(.*)$", line)
            if not m:
                m2 = re.match(r"^(\d+)[.)]\s*(.*)$", line)
                if m2:
                    m = m2
            if m and m.group(2):
                s = new_source(f"[{m.group(1)}]", m.group(2), i)
                by_refnum[m.group(1)] = s
                continue
            m3 = re.match(r"^[-*+]\s+(.*)$", line)
            if m3 and (URL_RE.search(m3.group(1)) or DOI_RE.search(m3.group(1))):
                new_source(f"참고문헌 {len(sources)+1}", m3.group(1), i)
                continue

    # 출처 간 인용 관계(순환 탐지): 항목 텍스트가 다른 출처의 [n]/URL/DOI를 언급
    for s in sources:
        for num, other in by_refnum.items():
            if other.id != s.id and re.search(rf"\[{num}\]", s.text):
                s.cites.add(other.id)
        for other in sources:
            if other.id == s.id:
                continue
            if other.url and other.url in s.text:
                s.cites.add(other.id)
            if other.doi and other.doi in s.text:
                s.cites.add(other.id)
        # 자기 인용(항목이 자기 [n]을 언급)
        for num, other in by_refnum.items():
            if other.id == s.id and re.search(rf"\[{num}\]", s.text):
                s.cites.add(s.id)
    return sources, by_refnum, by_footnote, by_url


def split_sentences(text):
    """문장 분리. 소수점·URL·약어는 보호한다."""
    t = text
    t = re.sub(r"(\d)\.(\d)", r"\1<\2>", t)  # 소수점 보호(임시)
    parts = re.split(r"(?<=[.!?。])\s+|(?<=[다요])\.\s+", t)
    out = []
    for p in parts:
        p = p.replace("<", ".").strip()
        if p:
            out.append(p)
    return out


def split_atomic(sentence):
    """복합문을 원자 주장으로 분해: 세미콜론, ', 그리고', '이며/이고' 접속."""
    parts = [sentence]
    # 세미콜론
    parts = [p for part in parts for p in re.split(r";\s*", part)]
    out = []
    for part in parts:
        subs = re.split(r",?\s*그리고\s+|,\s*또한\s+|,\s+and\s+", part)
        for s in subs:
            # 'A이며 B' / 'A이고 B' 패턴: 양쪽이 충분히 길 때만 분리
            m = re.match(r"^(.{10,}?)(?:이며|이고|이며,|이고,)\s+(.{8,})$", s)
            if m:
                out.append(m.group(1).strip())
                out.append(m.group(2).strip())
            else:
                out.append(s.strip())
    return [o for o in out if o]


def is_claim_sentence(s):
    """주장 문장인지 판정: 질문·메타·지시 문장 제외."""
    t = s.strip()
    if len(t) < 8:
        return False
    if t.endswith("?") or t.endswith("？"):
        return False
    low = t.lower()
    if any(low.startswith(p) for p in META_PREFIXES):
        return False
    if re.match(r"^(다음|아래|위|그림|표)\s", t):
        return False
    if set(t) <= set("-=*_ "):
        return False
    return True


def find_citations(text, by_refnum, by_footnote, by_url, sources, new_inline):
    """문장 안 인용 마커 → 출처 목록. new_inline(url)->Source 콜백으로 인라인 링크 등록."""
    found = []
    seen = set()

    def add(src, kind):
        if src is not None and src.id not in seen:
            seen.add(src.id)
            found.append((src, kind))

    for m in re.finditer(r"\[\^([^\]]+)\]", text):
        if m.group(1) in by_footnote:
            add(by_footnote[m.group(1)], "각주")
    for m in re.finditer(r"\[(\d+)\](?!\()", text):
        if m.group(1) in by_refnum:
            add(by_refnum[m.group(1)], "번호인용")
    for m in re.finditer(r"\[([^\]]*)\]\((https?://[^)\s]+)\)", text):
        url = _trim_url(m.group(2))
        add(by_url.get(url) or new_inline(url, m.group(1)), "인라인링크")
    for m in URL_RE.finditer(text):
        url = _trim_url(m.group(0))
        # 인라인 링크로 이미 잡힌 URL 제외
        if any(s.url == url for s, _ in found):
            continue
        add(by_url.get(url) or new_inline(url, url), "URL")
    for m in DOI_RE.finditer(text):
        doi = m.group(0).rstrip(".,;")
        match = next((s for s in sources if s.doi == doi), None)
        if match:
            add(match, "DOI")
    return found


def parse_claims(text):
    masked = mask_code(text)
    lines = masked.splitlines()
    sources, by_refnum, by_footnote, by_url = parse_sources(lines)

    def new_inline(url, label):
        sid = f"S{len(sources)+1}"
        s = Source(sid, label or url, url, url=url)
        sources.append(s)
        by_url[url] = s
        return s

    claims = []
    section = "(서두)"
    in_refs = False
    para_buffer = []  # (line_no, text) 문단 단위
    cid = [0]

    def flush_para():
        if not para_buffer:
            return
        block_lines = list(para_buffer)
        block_text = " ".join(t for _, t in block_lines)
        first_line = block_lines[0][0]
        para_buffer.clear()

        def line_of_sentence(sent):
            frag = sent.strip()[:12]
            for ln, t in block_lines:
                if frag and frag in t:
                    return ln
            return first_line
        sentences = [s for s in split_sentences(block_text) if is_claim_sentence(s)]
        # 문장별 인용 먼저 확정
        sent_cites = [find_citations(s, by_refnum, by_footnote, by_url, sources, new_inline)
                      for s in sentences]
        for si, sent in enumerate(sentences):
            for atomic in split_atomic(sent):
                if not is_claim_sentence(atomic) and len(atomic) < 8:
                    continue
                cid[0] += 1
                cites = find_citations(atomic, by_refnum, by_footnote, by_url, sources, new_inline)
                weak = False
                if not cites:
                    # 약한 연결: 같은 문단의 인접 문장이 인용을 갖고 있고
                    # 주제 토큰이 겹칠 때만 그 인용을 물려받는다 (무관한 문장은 근거없음 유지)
                    atoks = content_tokens(atomic)
                    for nj in (si - 1, si + 1):
                        if 0 <= nj < len(sentences) and sent_cites[nj]:
                            ntoks = content_tokens(sentences[nj])
                            if atoks and ntoks and len(atoks & ntoks) / len(atoks) >= 0.3:
                                cites = sent_cites[nj]
                                weak = True
                                break
                claims.append({
                    "id": f"C{cid[0]}",
                    "text": atomic.strip(),
                    "line": line_of_sentence(sent),
                    "section": section,
                    "sentence": sent,
                    "citations": cites,  # [(Source, kind)]
                    "weak_link": weak,
                    "quotes": extract_quotes_in(atomic),
                })

    for i, raw in enumerate(lines, 1):
        line = raw.strip()
        if re.match(r"^#{1,6}\s", line):
            flush_para()
            section = re.sub(r"^#{1,6}\s*", "", line)
            in_refs = bool(REF_HEADING_RE.match(line))
            continue
        if in_refs:
            continue
        if re.match(r"^\[\^[^\]]+\]:", line):
            continue
        if not line:
            flush_para()
            continue
        # 표: 헤더/구분선 제외, 데이터 행은 주장 후보
        if line.startswith("|"):
            if re.match(r"^\|[\s:|-]+\|$", line):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            row_text = " ".join(c for c in cells if c)
            if row_text and not re.match(r"^(항목|구분|내용|주장|근거)$", cells[0]):
                para_buffer.append((i, row_text))
                flush_para()
            continue
        # 목록 항목은 독립 블록
        m = re.match(r"^(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if m:
            flush_para()
            para_buffer.append((i, re.sub(r"^\[[ xX]\]\s*", "", m.group(1))))
            flush_para()
            continue
        # 인용 블록(>)은 근거 스니펫 후보로 문단에 포함
        para_buffer.append((i, re.sub(r"^>\s?", "", line)))
    flush_para()
    return claims, sources


# ---------------------------------------------------------------------------
# 주장-인용 분류 (규칙+휴리스틱)
# ---------------------------------------------------------------------------

def classify_link(claim, source, verify_text=None, quote_verified=None):
    """(stance, confidence, reasons) 반환.

    근거 본문 우선순위: 검증 본문(verify) > 주장 문장 내 인용문 > 출처 스니펫 > 없음.
    """
    reasons = []
    sent = claim["sentence"] + " " + claim["text"]
    low = sent.lower()
    claim_tokens = content_tokens(claim["text"])
    claim_neg = has_negation(claim["text"])
    claim_nums = extract_numbers(claim["text"])

    evidence = None
    evidence_kind = None
    if verify_text:
        evidence, evidence_kind = verify_text, "검증본문"
    elif claim["quotes"]:
        evidence, evidence_kind = claim["quotes"][0], "문장내 인용문"
    elif source.snippet:
        evidence, evidence_kind = source.snippet, "출처 스니펫"

    refute_cue = any(c in low for c in REFUTE_CUES)
    hedge_cue = any(c in low for c in HEDGE_CUES)
    mention_cue = any(c in low for c in MENTION_CUES)

    # 인용문이 실제 본문에 없음(source_checker 대조) → 문맥이탈(위조 의심)
    if quote_verified is False:
        return "문맥이탈", 0.9, ["인용문이 출처 본문에서 확인되지 않음(source_checker 대조 실패) — 인용 위조/문맥이탈 의심"]

    if evidence is None:
        if refute_cue:
            return "반박", 0.6, ["반박 단서 표현 존재, 근거 본문 미확인"]
        if mention_cue:
            return "언급", 0.65, ["단순 언급/소개 맥락, 근거 본문 없음"]
        return "언급", 0.45, ["근거 본문(스니펫/인용문) 없음 — 지지 여부 검증 불가, 언급으로 분류"]

    ev_tokens = content_tokens(evidence)
    ev_neg = has_negation(evidence)
    ov = overlap_recall(claim_tokens, ev_tokens)
    reasons.append(f"근거({evidence_kind}) 토큰 겹침 {ov:.2f}")

    # 수치 대조
    ev_nums = extract_numbers(evidence)
    num_conflict = False
    num_match = False
    for cv, cu in claim_nums:
        for ev, eu in ev_nums:
            if cu == eu and cu != "":
                if abs(cv - ev) < 1e-9:
                    num_match = True
                else:
                    num_conflict = True
    if num_match:
        reasons.append("수치 일치")
    if num_conflict:
        reasons.append("수치 충돌")

    polarity_mismatch = claim_neg != ev_neg

    if ov < 0.3:
        return "문맥이탈", 0.75, reasons + ["근거 본문이 주장 주제와 겹치지 않음 — 인용이 주장을 뒷받침하지 않음"]
    if polarity_mismatch and ov >= 0.3:
        return "반박", 0.8, reasons + ["주장과 근거의 극성(부정 여부) 불일치"]
    if refute_cue and ov >= 0.3:
        return "반박", 0.7, reasons + ["반박 단서 표현 + 근거 주제 일치"]
    if num_conflict and not num_match:
        return "반박", 0.7, reasons + ["같은 단위 수치 충돌"]
    if hedge_cue:
        return "부분지지", 0.7, reasons + ["한정/부분 표현 존재"]
    if ov >= 0.6:
        conf = 0.85 if num_match else 0.75
        return "지지", conf, reasons + ["근거가 주장 내용을 충분히 포함"]
    if ov >= 0.3:
        return "부분지지", 0.6, reasons + ["근거가 주장의 일부만 포함"]
    return "언급", 0.4, reasons


def aggregate_claim_status(links):
    """링크 분류들을 주장 단위 상태로 집계."""
    if not links:
        return "근거없음"
    stances = [s for s, _, _ in links]
    if "반박" in stances and "지지" in stances:
        return "부분지지"  # 지지와 반박 공존 → 부분지지(논쟁 중)
    if "반박" in stances:
        return "반박"
    if "문맥이탈" in stances and "지지" not in stances and "부분지지" not in stances:
        return "문맥이탈"
    if "지지" in stances:
        return "지지"
    if "부분지지" in stances:
        return "부분지지"
    if "문맥이탈" in stances:
        return "문맥이탈"
    return "언급"


# ---------------------------------------------------------------------------
# 그래프 분석 (자체 구현: Tarjan SCC, 연결 요소)
# ---------------------------------------------------------------------------

def tarjan_scc(nodes, edges):
    """edges: dict node -> set(node). SCC 목록 반환."""
    index_counter = [0]
    stack = []
    lowlink = {}
    index = {}
    on_stack = defaultdict(bool)
    result = []

    sys.setrecursionlimit(10000)

    def strongconnect(v):
        index[v] = index_counter[0]
        lowlink[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack[v] = True
        for w in edges.get(v, ()):
            if w not in index:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif on_stack[w]:
                lowlink[v] = min(lowlink[v], index[w])
        if lowlink[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack[w] = False
                comp.append(w)
                if w == v:
                    break
            result.append(comp)

    for v in nodes:
        if v not in index:
            strongconnect(v)
    return result


def detect_cycles(sources):
    edges = {s.id: set(s.cites) for s in sources}
    cycles = []
    for comp in tarjan_scc([s.id for s in sources], edges):
        if len(comp) > 1:
            cycles.append(sorted(comp))
        elif comp and comp[0] in edges.get(comp[0], set()):
            cycles.append(comp)  # 자기 인용
    return cycles


def detect_contradictions(claims, claim_links):
    """모순 쌍 탐지: (a) 수치 충돌 (b) 극성 충돌 (c) 같은 출처의 상반된 입장."""
    pairs = []
    toks = {c["id"]: content_tokens(c["text"]) for c in claims}
    for i, a in enumerate(claims):
        for b in claims[i + 1:]:
            ta, tb = toks[a["id"]], toks[b["id"]]
            if not ta or not tb:
                continue
            jac = len(ta & tb) / len(ta | tb)
            if jac < 0.35:
                continue
            # 수치 충돌
            na, nb = extract_numbers(a["text"]), extract_numbers(b["text"])
            conflict = any(cu == eu and cu != "" and abs(cv - ev) > 1e-9
                           for cv, cu in na for ev, eu in nb)
            if conflict:
                pairs.append((a["id"], b["id"], f"수치 충돌 (주제 유사도 {jac:.2f})"))
                continue
            # 극성 충돌
            if has_negation(a["text"]) != has_negation(b["text"]):
                pairs.append((a["id"], b["id"], f"극성(부정) 충돌 (주제 유사도 {jac:.2f})"))
    # 같은 주장에 대한 출처 간 입장 충돌(지지 vs 반박)
    for c in claims:
        stances = {s for s, _, _ in claim_links.get(c["id"], [])}
        if "지지" in stances and "반박" in stances:
            pairs.append((c["id"], c["id"], "같은 주장에 지지·반박 출처 공존 (출처 간 모순)"))
    return pairs


def source_concentration(claims):
    """출처별 인용 주장 수와 HHI 집중도."""
    counts = defaultdict(int)
    for c in claims:
        for s, _ in c["citations"]:
            counts[s.id] += 1
    total = sum(counts.values()) or 1
    hhi = sum((v / total) ** 2 for v in counts.values())
    return dict(counts), hhi


# ---------------------------------------------------------------------------
# 건강도·감사 리포트
# ---------------------------------------------------------------------------

def health_score(claims, statuses, cycles, contradictions, single_source_ids):
    if not claims:
        return 0, "D", ["주장이 없어 건강도를 산정할 수 없음"]
    score = 100.0
    notes = []
    n = len(claims)
    uncited = sum(1 for s in statuses.values() if s == "근거없음")
    if uncited:
        pen = 30 * uncited / n
        score -= pen
        notes.append(f"근거없음 주장 {uncited}/{n}건 (-{pen:.0f})")
    for stance, per, cap in [("문맥이탈", 8, 24), ("반박", 6, 18)]:
        cnt = sum(1 for s in statuses.values() if s == stance)
        if cnt:
            pen = min(cap, per * cnt)
            score -= pen
            notes.append(f"{stance} 주장 {cnt}건 (-{pen})")
    if cycles:
        pen = min(20, 10 * len(cycles))
        score -= pen
        notes.append(f"순환 인용 {len(cycles)}건 (-{pen})")
    if contradictions:
        pen = min(18, 6 * len(contradictions))
        score -= pen
        notes.append(f"모순 쌍 {len(contradictions)}건 (-{pen})")
    if n and len(single_source_ids) / n > 0.5:
        score -= 10
        notes.append(f"단일출처 의존 주장 비율 {len(single_source_ids)/n:.0%} (-10)")
    mention = sum(1 for s in statuses.values() if s == "언급")
    if n and mention / n > 0.4:
        score -= 5
        notes.append(f"언급(검증 불가) 비율 {mention/n:.0%} (-5)")
    score = max(0.0, min(100.0, score))
    grade = "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 50 else "D"
    return round(score, 1), grade, notes


def build_report(src_name, claims, sources, claim_links, statuses, cycles,
                 contradictions, single_ids, conc, hhi, score, grade, notes,
                 verified=False):
    n = len(claims)
    dist = {s: sum(1 for v in statuses.values() if v == s) for s in STANCES + ["근거없음"]}
    cited = n - dist["근거없음"]
    src_by_id = {s.id: s for s in sources}
    confs = [cf for links in claim_links.values() for _, cf, _ in links]
    avg_conf = sum(confs) / len(confs) if confs else 0.0

    L = []
    L.append(f"# ClaimGraph 감사 리포트: {src_name}")
    L.append("")
    L.append(f"- 감사 일시: {datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S KST')}")
    L.append(f"- 도구: claimgraph v{VERSION} (규칙+휴리스틱 분류, 확신도 병행)")
    L.append(f"- 본문 검증(source_checker 연동): {'실행함' if verified else '미실행 (오프라인 휴리스틱)'}")
    L.append("")
    L.append("## 건강도")
    L.append("")
    L.append("| 지표 | 값 |")
    L.append("|---|---|")
    L.append(f"| **건강도 점수** | **{score} / 100 (등급 {grade})** |")
    L.append(f"| 총 원자 주장 | {n}건 |")
    L.append(f"| 인용 연결 주장 | {cited}건 ({cited/n:.0%})" if n else "| 인용 연결 주장 | 0건 |")
    L.append(f"| 근거없음 주장 | {dist['근거없음']}건 |")
    L.append(f"| 지지 / 부분지지 / 반박 / 언급 / 문맥이탈 | {dist['지지']} / {dist['부분지지']} / {dist['반박']} / {dist['언급']} / {dist['문맥이탈']} |")
    L.append(f"| 단일출처 의존 주장 | {len(single_ids)}건 ({len(single_ids)/n:.0%})" if n else "| 단일출처 의존 주장 | 0건 |")
    L.append(f"| 출처 집중도(HHI) | {hhi:.2f} (1에 가까울수록 단일 출처 쏠림) |")
    L.append(f"| 순환 인용 | {len(cycles)}건 |")
    L.append(f"| 모순 쌍 | {len(contradictions)}건 |")
    L.append(f"| 평균 분류 확신도 | {avg_conf:.2f} |")
    L.append("")
    if notes:
        L.append("감점 사유:")
        for nt in notes:
            L.append(f"- {nt}")
        L.append("")

    L.append("## 주장-근거 그래프")
    L.append("")
    L.append("| 주장 | 줄 | 주장 내용 | 연결 출처 | 분류 | 확신도 | 근거 |")
    L.append("|---|---|---|---|---|---|---|")
    for c in claims:
        links = claim_links.get(c["id"], [])
        status = statuses[c["id"]]
        if not links:
            L.append(f"| {c['id']} | {c['line']} | {c['text'].replace('|', chr(92)+'|')} | (없음) | 근거없음 | - | 인용 없음 |")
        for (stance, conf, reasons), (src, kind) in zip(links, c["citations"]):
            L.append(f"| {c['id']} | {c['line']} | {c['text'].replace('|', chr(92)+'|')} | {src.id} {src.label} ({kind}) | {stance} | {conf:.2f} | {'; '.join(reasons).replace('|', chr(92)+'|')} |")
    L.append("")

    L.append("## 단일출처 의존")
    L.append("")
    if single_ids:
        L.append("아래 주장은 출처 1건에만 의존한다. 독립 corroboration(교차 확인)이 필요하다.")
        L.append("")
        for cid in single_ids:
            c = next(x for x in claims if x["id"] == cid)
            s = c["citations"][0][0]
            L.append(f"- {cid} (줄 {c['line']}): {c['text']} — 유일 출처 {s.id} {s.label}")
    else:
        L.append("단일출처 의존 주장 없음.")
    L.append("")
    if conc:
        top = max(conc.items(), key=lambda kv: kv[1])
        L.append(f"최다 인용 출처: {top[0]} {src_by_id[top[0]].label} — {top[1]}건 주장 인용.")
        L.append("")

    L.append("## 순환 인용")
    L.append("")
    if cycles:
        for comp in cycles:
            labels = " → ".join(f"{sid}({src_by_id[sid].label})" for sid in comp)
            L.append(f"- 순환 그룹: {labels} → (시작점으로 복귀) — 서로를 근거로 삼는 순환 구조, 독립 근거로 볼 수 없음")
    else:
        L.append("순환 인용 없음.")
    L.append("")

    L.append("## 모순 쌍")
    L.append("")
    if contradictions:
        for a, b, why in contradictions:
            if a == b:
                L.append(f"- {a}: {why}")
            else:
                ca = next(x for x in claims if x["id"] == a)
                cb = next(x for x in claims if x["id"] == b)
                L.append(f"- {a} ↔ {b}: {why}")
                L.append(f"  - {a}: {ca['text']}")
                L.append(f"  - {b}: {cb['text']}")
    else:
        L.append("모순 쌍 없음.")
    L.append("")

    L.append("## 출처 목록")
    L.append("")
    L.append("| ID | 라벨 | URL/DOI | 근거 스니펫 | 인용 주장 수 |")
    L.append("|---|---|---|---|---|")
    for s in sources:
        ref = s.url or (f"DOI {s.doi}" if s.doi else "-")
        snip = (s.snippet or "-").replace("|", "\\|")
        L.append(f"| {s.id} | {s.label} | {ref} | {snip} | {conc.get(s.id, 0)} |")
    L.append("")
    L.append("## 분류 기준과 한계")
    L.append("")
    L.append("- **지지**: 근거 본문(인용문/스니펫/검증 본문)이 주장 내용 토큰의 60% 이상을 포함하고 극성·수치가 일치.")
    L.append("- **부분지지**: 겹침 30~60%이거나 한정·부분 표현(일부, 부분적으로 등)이 있음. 지지·반박 출처 공존 시에도 부분지지로 집계.")
    L.append("- **반박**: 극성 불일치, 같은 단위 수치 충돌, 또는 반박 단서 표현과 근거 주제 일치.")
    L.append("- **언급**: 근거 본문이 없어 지지 여부를 검증할 수 없는 인용(단순 나열·소개 포함).")
    L.append("- **문맥이탈**: 근거 본문이 주장 주제와 겹치지 않거나(겹침 30% 미만), --verify 대조에서 인용문이 본문에 없음.")
    L.append("- 한계: 어휘 겹침 기반 휴리스틱이라 동의어·패러프레이즈가 많으면 부분지지/문맥이탈로 과소평가될 수 있다. 확신도가 낮은 항목은 사람이 원문을 확인해야 한다.")
    L.append("- 후속 조치: 반박·문맥이탈·모순 주장은 반증 헌터(hunter.py)로 넘겨 반증 탐색을 수행하라. `--hunter-export`로 헌터 입력 JSON을 만들 수 있다.")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# source_checker 연동 (--verify)
# ---------------------------------------------------------------------------

def load_source_checker():
    here = Path(__file__).resolve().parent
    for cand in [here.parent, here]:
        if (cand / "source_checker.py").exists():
            sys.path.insert(0, str(cand))
            try:
                import source_checker  # noqa
                return source_checker
            except Exception:
                return None
    return None


def verify_sources(sources, timeout=10.0, fetcher=None):
    """출처 URL 본문을 가져온다. 반환: {source_id: 본문텍스트}. fetcher 주입 시 네트워크 미사용(테스트용)."""
    bodies = {}
    if fetcher is not None:
        for s in sources:
            if s.url:
                bodies[s.id] = fetcher(s.url) or ""
        return bodies
    sc = load_source_checker()
    if sc is None:
        return bodies
    for s in sources:
        if s.url:
            r = sc.check_url(s.url, timeout)
            bodies[s.id] = r.get("body_text", "") if r.get("ok") else ""
    return bodies


# ---------------------------------------------------------------------------
# 감사 실행
# ---------------------------------------------------------------------------

def audit_text(text, verify=False, timeout=10.0, fetcher=None):
    claims, sources = parse_claims(text)
    bodies = verify_sources(sources, timeout=timeout, fetcher=fetcher) if verify else {}
    sc = load_source_checker() if verify else None

    claim_links = {}
    statuses = {}
    for c in claims:
        links = []
        for src, kind in c["citations"]:
            vtext = bodies.get(src.id) or None
            qv = None
            if verify and c["quotes"] and src.url:
                body = bodies.get(src.id, "")
                if sc is not None:
                    found, _ = sc.quote_found(c["quotes"][0],
                                              [{"ok": bool(body), "body_text": body,
                                                "final_url": src.url}])
                    qv = found
                else:
                    qv = c["quotes"][0].lower() in body.lower()
            stance, conf, reasons = classify_link(c, src, verify_text=vtext, quote_verified=qv)
            if c["weak_link"]:
                conf = round(conf * 0.7, 2)
                reasons = reasons + ["문단 단위 약한 연결(문장 내 인용 아님)"]
            links.append((stance, conf, reasons))
        claim_links[c["id"]] = links
        statuses[c["id"]] = aggregate_claim_status(links)

    cycles = detect_cycles(sources)
    contradictions = detect_contradictions(claims, claim_links)
    single_ids = [c["id"] for c in claims
                  if len({s.id for s, _ in c["citations"]}) == 1]
    conc, hhi = source_concentration(claims)
    score, grade, notes = health_score(claims, statuses, cycles, contradictions, single_ids)
    return {
        "claims": claims, "sources": sources, "claim_links": claim_links,
        "statuses": statuses, "cycles": cycles, "contradictions": contradictions,
        "single_ids": single_ids, "conc": conc, "hhi": hhi,
        "score": score, "grade": grade, "notes": notes,
    }


def critical_issues(res):
    st = res["statuses"]
    issues = []
    if any(v == "반박" for v in st.values()):
        issues.append("반박 주장 존재")
    if any(v == "문맥이탈" for v in st.values()):
        issues.append("문맥이탈 주장 존재")
    if res["cycles"]:
        issues.append("순환 인용 존재")
    if res["contradictions"]:
        issues.append("모순 쌍 존재")
    if res["score"] < 70:
        issues.append(f"건강도 {res['score']} < 70")
    return issues


def hunter_export(res):
    """반증 헌터(hunter.py hunt-plan) 입력 JSON 형식으로 내보낸다."""
    out = []
    for c in res["claims"]:
        srcs = []
        doi = None
        for s, _ in c["citations"]:
            srcs.append(s.url or s.label)
            if s.doi:
                doi = s.doi
        item = {
            "claim_id": c["id"],
            "claim": c["text"],
            "sources": srcs,
            "source_count": len(srcs),
            "claimgraph_status": res["statuses"][c["id"]],
        }
        if doi:
            item["doi"] = doi
        if len(srcs) == 1:
            item["single_source"] = True
        out.append(item)
    return {"claims": out}


def cmd_audit(args):
    src = Path(args.report)
    if not src.is_file():
        print(f"오류: 입력 파일이 없습니다: {src}", file=sys.stderr)
        return 2
    try:
        text = src.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        print(f"오류: 입력 파일을 읽을 수 없습니다: {e}", file=sys.stderr)
        return 2
    if not text.strip():
        print("오류: 입력 파일이 비어 있습니다.", file=sys.stderr)
        return 2

    res = audit_text(text, verify=args.verify, timeout=args.timeout)
    if not res["claims"]:
        print("오류: 보고서에서 원자 주장을 찾지 못했습니다.", file=sys.stderr)
        return 2

    report = build_report(src.name, res["claims"], res["sources"], res["claim_links"],
                          res["statuses"], res["cycles"], res["contradictions"],
                          res["single_ids"], res["conc"], res["hhi"], res["score"],
                          res["grade"], res["notes"], verified=args.verify)
    out_path = Path(args.output) if args.output else src.with_name(src.stem + ".claimgraph.md")
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report, encoding="utf-8")
    except OSError as e:
        print(f"오류: 리포트를 쓸 수 없습니다: {e}", file=sys.stderr)
        return 2

    if args.json:
        payload = {
            "tool": "claimgraph", "version": VERSION, "source": str(src),
            "health": {"score": res["score"], "grade": res["grade"], "notes": res["notes"]},
            "claims": [{"id": c["id"], "text": c["text"], "line": c["line"],
                        "section": c["section"], "status": res["statuses"][c["id"]],
                        "links": [{"source": s.id, "label": s.label, "kind": k,
                                   "stance": st, "confidence": cf, "reasons": rs}
                                  for (st, cf, rs), (s, k) in zip(res["claim_links"][c["id"]], c["citations"])]}
                       for c in res["claims"]],
            "sources": [{"id": s.id, "label": s.label, "url": s.url, "doi": s.doi,
                         "snippet": s.snippet, "cites": sorted(s.cites)} for s in res["sources"]],
            "cycles": res["cycles"],
            "contradictions": [{"a": a, "b": b, "reason": w} for a, b, w in res["contradictions"]],
            "single_source_claims": res["single_ids"],
            "hhi": res["hhi"],
        }
        try:
            Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"오류: JSON을 쓸 수 없습니다: {e}", file=sys.stderr)
            return 2

    if args.hunter_export:
        try:
            Path(args.hunter_export).write_text(
                json.dumps(hunter_export(res), ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as e:
            print(f"오류: 헌터 내보내기를 쓸 수 없습니다: {e}", file=sys.stderr)
            return 2

    issues = critical_issues(res)
    print(f"[claimgraph] 주장 {len(res['claims'])}건, 출처 {len(res['sources'])}건, "
          f"건강도 {res['score']} ({res['grade']}) → {out_path}")
    for c in res["claims"]:
        print(f"  - {c['id']} [{res['statuses'][c['id']]}] {c['text'][:60]}")
    if res["cycles"]:
        print(f"  순환 인용: {res['cycles']}")
    if res["contradictions"]:
        print(f"  모순 쌍: {len(res['contradictions'])}건")
    if issues:
        print(f"판정: 문제 발견 ({'; '.join(issues)}) (종료 코드 1)")
        return 1
    print("판정: 건강 (종료 코드 0)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="claimgraph.py",
                                 description="ClaimGraph — 보고서 주장-근거 그래프 감사 도구")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("audit", help="보고서 마크다운 감사 → 건강도 리포트")
    p.add_argument("report", help="감사할 보고서 마크다운 파일")
    p.add_argument("-o", "--output", help="리포트 출력 경로 (기본: <입력>.claimgraph.md)")
    p.add_argument("--json", help="기계 판독용 JSON 결과 저장 경로")
    p.add_argument("--hunter-export", help="반증 헌터 입력 JSON 저장 경로")
    p.add_argument("--verify", action="store_true",
                   help="source_checker로 출처 본문을 가져와 인용 존재까지 대조 (네트워크 사용)")
    p.add_argument("--timeout", type=float, default=10.0, help="--verify 시 URL당 타임아웃 초")
    args = ap.parse_args(argv)
    if args.cmd == "audit":
        if args.timeout <= 0:
            print("오류: --timeout은 0보다 커야 합니다.", file=sys.stderr)
            return 2
        return cmd_audit(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
