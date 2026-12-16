#!/usr/bin/env python3
"""suno_checker.py — Suno 제출 전 가사/스타일 태그 사전 검수 게이트.

가사 텍스트와 스타일 태그를 입력받아 구조 태그 누락, 긴 줄,
후렴 반복 부족, 태그 중복·충돌, 실존 아티스트 이름 언급을 점검한다.
문제(ERROR) 발견 시 종료 코드 1, 통과 시 0.

사용 예:
  python3 suno_checker.py lyrics.txt --style "k-pop, female vocal, upbeat"
  python3 suno_checker.py lyrics.txt --style-file style.txt --report report.txt
  python3 suno_checker.py lyrics.txt --style "..." --json
  cat lyrics.txt | python3 suno_checker.py - --style "..."
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

# 실존 아티스트 차단 목록 (Suno 정책상 실존 아티스트 모방/언급 금지 대응용 간단 목록)
ARTIST_BLOCKLIST = [
    # K-pop / 한국
    "BTS", "방탄소년단", "BLACKPINK", "블랙핑크", "IU", "아이유", "NewJeans", "뉴진스",
    "aespa", "에스파", "TWICE", "트와이스", "EXO", "엑소", "SEVENTEEN", "세븐틴",
    "Stray Kids", "스트레이 키즈", "IVE", "아이브", "LE SSERAFIM", "르세라핌",
    "BIGBANG", "빅뱅", "G-DRAGON", "지드래곤", "PSY", "싸이", "Taeyeon", "태연",
    "Jungkook", "정국", "Jimin", "지민", "Rosé", "로제", "Jennie", "제니", "Lisa", "리사",
    "Ed Sheeran", "Taylor Swift", "테일러 스위프트", "Ariana Grande", "아리아나 그란데",
    "Billie Eilish", "빌리 아일리시", "Drake", "드레이크", "Eminem", "에미넴",
    "Justin Bieber", "저스틴 비버", "Beyoncé", "Beyonce", "비욘세", "Bruno Mars", "브루노 마스",
    "The Weeknd", "위켄드", "Dua Lipa", "두아 리파", "Coldplay", "콜드플레이",
    "Maroon 5", "Imagine Dragons", "Adele", "아델", "Rihanna", "리아나",
    "YOASOBI", "요아소비", "Ado", "아도", "Hatsune Miku", "하츠네 미쿠",
    "Queen", "퀸", "The Beatles", "비틀즈", "Michael Jackson", "마이클 잭슨",
]

# 구조 태그 정규식: [Verse], [Verse 1], [Chorus], [Pre-Chorus], [Bridge], [Intro], [Outro], [Hook], [Instrumental] 등
STRUCT_TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$", re.MULTILINE)
INLINE_TAG_RE = re.compile(r"\[([^\]]+)\]")

KNOWN_STRUCT_TAGS = {
    "intro", "verse", "pre-chorus", "prechorus", "chorus", "hook", "post-chorus",
    "bridge", "outro", "instrumental", "interlude", "break", "drop", "build",
    "refrain", "ending", "solo", "guitar solo", "piano solo",
}

# 스타일 태그 충돌 쌍 (양쪽이 동시에 있으면 충돌)
STYLE_CONFLICTS = [
    ({"male vocal", "male vocals", "male voice", "male voices", "male singer",
      "남성 보컬", "남자 보컬", "남성보컬", "남자보컬"},
     {"female vocal", "female vocals", "female voice", "female voices", "female singer",
      "여성 보컬", "여자 보컬", "여성보컬", "여자보컬"},
     "남성 보컬과 여성 보컬이 동시에 지정됨"),
    ({"instrumental", "instrumental only", "no vocals", "no vocal", "no singing",
      "without vocals", "연주곡", "보컬 없음", "무보컬"},
     {"vocal", "vocals", "singing", "보컬", "노래"},
     "연주곡(instrumental)과 보컬 지정이 충돌함"),
    ({"slow", "ballad", "느린", "발라드"},
     {"fast tempo", "high energy", "upbeat fast", "빠른 템포", "신나는 댄스"},
     "느린 발라드와 빠른/고에너지 지정이 충돌할 수 있음"),
    ({"acoustic", "어쿠스틱"},
     {"edm", "electronic dance", "synthwave heavy"},
     "어쿠스틱과 강한 전자음악 지정이 충돌할 수 있음"),
    ({"children", "kids song", "동요"},
     {"explicit", "dark horror", "공포"},
     "동요/어린이 곡과 어두운/노골적 분위기가 충돌함"),
]

# 구조 태그 충돌: Instrumental 섹션에 가사가 있는 경우 등에서 사용
SUNO_LYRICS_CHAR_LIMIT = 5000
SUNO_STYLE_CHAR_LIMIT = 1000  # 보수적 경고 기준 (실제 제한은 버전에 따라 다름)


def normalize_tag(raw: str) -> str:
    t = raw.strip().lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\([^)]*\)", "", t).strip()          # [Chorus (x2)] -> chorus
    t = t.split(":")[0].strip()                        # [Verse 1: 도입] -> verse 1
    t = re.sub(r"\s*x\s*\d+$", "", t)                  # chorus x2 -> chorus
    t = re.sub(r"\s*\d+$", "", t)                      # Verse 1 -> verse, Chorus 2 -> chorus
    t = re.sub(r"^(final|last)\s+", "", t)             # [Final Chorus] -> chorus
    t = re.sub(r"\s*\d+$", "", t)
    t = t.replace("pre chorus", "pre-chorus").replace("post chorus", "post-chorus")
    return t.strip()


# 일반명사와 겹치는 실존 아티스트 이름: 가사에서는 대문자 고유명사 표기일 때만,
# 스타일 태그에서는 대소문자 무관하게 아티스트 언급으로 본다 (오탐 방지).
COMMON_WORD_ARTISTS = {"queen"}


INLINE_STRUCT_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(.+)$")


def parse_sections(lyrics: str):
    """[(tag_raw, tag_base, body_text, start_line_no), ...] 반환. 태그 없는 앞부분은 tag=None.

    '[Chorus] 가사...'처럼 태그와 가사가 같은 줄에 있는 인라인 형식도
    알려진 구조 태그에 한해 섹션 시작으로 인정한다.
    """
    lines = lyrics.splitlines()
    sections = []
    current = None
    buf = []
    start_line = 1
    for i, line in enumerate(lines, 1):
        m = STRUCT_TAG_RE.match(line)
        inline_body = None
        if not m:
            mi = INLINE_STRUCT_RE.match(line)
            if mi and normalize_tag(mi.group(1)) in KNOWN_STRUCT_TAGS:
                m = mi
                inline_body = mi.group(2)
        if m:
            if current is not None or buf:
                sections.append((current, normalize_tag(current) if current else None, "\n".join(buf), start_line))
            current = m.group(1).strip()
            buf = [inline_body] if inline_body is not None else []
            start_line = i
        else:
            buf.append(line)
    sections.append((current, normalize_tag(current) if current else None, "\n".join(buf), start_line))
    # 태그 없고 본문도 비어 있는 선행 섹션 제거
    sections = [s for s in sections if not (s[0] is None and not s[2].strip())]
    return sections


def check(lyrics: str, style: str, max_line_len: int = 80, warn_line_len: int = 60,
          min_chorus: int = 2, strict: bool = False):
    issues = []  # (level, code, message) level: ERROR/WARN/INFO

    def err(code, msg): issues.append(("ERROR", code, msg))
    def warn(code, msg): issues.append(("WARN", code, msg))
    def info(code, msg): issues.append(("INFO", code, msg))

    if not lyrics.strip():
        err("EMPTY_LYRICS", "가사가 비어 있습니다.")
        return issues, {}

    sections = parse_sections(lyrics)
    tags_raw = [s[0] for s in sections if s[0]]
    tags_base = [s[1] for s in sections if s[1]]
    counter = Counter(tags_base)

    # 태그만 있고 실제 가사 내용이 없는 경우 (빈 가사와 동일하게 제출 불가)
    if not any(s[2].strip() for s in sections):
        err("NO_LYRICS_CONTENT", "구조 태그만 있고 실제 가사 내용이 없습니다. 가사를 입력하세요.")

    # 1) 구조 태그 누락
    if not tags_raw:
        err("NO_STRUCT_TAGS", "구조 태그([Verse], [Chorus] 등)가 전혀 없습니다. Suno가 곡 구조를 파악하기 어렵습니다.")
    if counter.get("verse", 0) == 0:
        err("MISSING_VERSE", "[Verse] 태그가 없습니다.")
    if counter.get("chorus", 0) == 0 and counter.get("hook", 0) == 0:
        err("MISSING_CHORUS", "[Chorus](또는 [Hook]) 태그가 없습니다.")
    if counter.get("intro", 0) == 0:
        warn("MISSING_INTRO", "[Intro] 태그가 없습니다 (선택 사항이지만 권장).")
    if counter.get("bridge", 0) == 0:
        warn("MISSING_BRIDGE", "[Bridge] 태그가 없습니다 (곡 전개상 권장).")
    if counter.get("outro", 0) == 0:
        warn("MISSING_OUTRO", "[Outro] 태그가 없습니다 (마무리 구간 권장).")

    # 알 수 없는 구조 태그
    for raw, base, _body, ln in sections:
        if raw and base not in KNOWN_STRUCT_TAGS:
            warn("UNKNOWN_TAG", f"{ln}행: 알 수 없는 구조 태그 '[{raw}]' — Suno가 무시할 수 있습니다.")

    # 2) 지나치게 긴 줄
    long_lines = []
    for i, line in enumerate(lyrics.splitlines(), 1):
        s = line.strip()
        if not s or STRUCT_TAG_RE.match(line):
            continue
        mi = INLINE_STRUCT_RE.match(line)
        if mi and normalize_tag(mi.group(1)) in KNOWN_STRUCT_TAGS:
            s = mi.group(2).strip()  # 인라인 태그는 빼고 가사 부분만 측정
        n = len(s)
        if n > max_line_len:
            err("LONG_LINE", f"{i}행: {n}자 (제한 {max_line_len}자 초과) — \"{s[:40]}...\" 줄을 나누세요.")
            long_lines.append(i)
        elif n > warn_line_len:
            warn("LONG_LINE_WARN", f"{i}행: {n}자 (권장 {warn_line_len}자 초과) — 호흡 단위로 나눌지 검토하세요.")

    # 3) 후렴 반복 부족
    chorus_count = counter.get("chorus", 0) + counter.get("hook", 0)
    if 0 < chorus_count < min_chorus:
        msg = f"후렴([Chorus]/[Hook])이 {chorus_count}회뿐입니다 (권장 최소 {min_chorus}회). 반복을 늘리면 곡이 더 잘 잡힙니다."
        if strict:
            err("CHORUS_REPEAT", msg)
        else:
            warn("CHORUS_REPEAT", msg)
    # 후렴 본문 반복 여부: 후렴 섹션 본문이 서로 다르면 경고
    chorus_bodies = [re.sub(r"\s+", " ", s[2].strip().lower()) for s in sections if s[1] in ("chorus", "hook")]
    if len(chorus_bodies) >= 2:
        uniq = set(b for b in chorus_bodies if b)
        if len(uniq) == len(chorus_bodies) and len(uniq) > 1:
            warn("CHORUS_TEXT_DIFFERS", "후렴 구간마다 가사가 모두 다릅니다. 핵심 후렴구는 반복하는 편이 좋습니다.")
        elif len(uniq) == 1:
            info("CHORUS_REPEATED", f"후렴 가사가 {len(chorus_bodies)}회 동일하게 반복됩니다. 좋습니다.")

    # 빈 섹션 (태그만 있고 본문 없음) — Instrumental 계열은 예외
    for raw, base, body, ln in sections:
        if raw and base not in ("instrumental", "interlude", "break", "solo", "guitar solo", "piano solo", "drop") and not body.strip():
            warn("EMPTY_SECTION", f"{ln}행: '[{raw}]' 섹션에 가사가 없습니다.")

    # Instrumental 섹션에 가사가 있으면 충돌
    for raw, base, body, ln in sections:
        if base == "instrumental" and body.strip():
            warn("INSTRUMENTAL_WITH_LYRICS", f"{ln}행: [Instrumental] 섹션에 가사가 들어 있습니다. 보컬이 나올 수 있습니다.")

    # 4) 태그 중복·충돌 (구조 태그)
    # 연속 중복: 같은 태그가 바로 연달아
    prev = None
    for raw, base, _b, ln in sections:
        if base and base == prev:
            warn("DUPLICATE_TAG", f"{ln}행: '[{raw}]' 태그가 바로 앞에 이어서 중복됩니다.")
        prev = base
    # 번호 없는 Verse 반복 등: [Verse]가 3회 이상 번호 없이
    verse_raws = [r for r in tags_raw if normalize_tag(r) == "verse"]
    if len(verse_raws) >= 3 and all(not re.search(r"\d", r) for r in verse_raws):
        warn("VERSE_NUMBERING", "[Verse]가 번호 없이 3회 이상 반복됩니다. [Verse 1], [Verse 2]처럼 번호를 붙이세요.")
    # 인라인 태그 중복 (한 줄에 같은 대괄호 태그 2개 이상 등)
    for i, line in enumerate(lyrics.splitlines(), 1):
        inline = INLINE_TAG_RE.findall(line)
        if len(inline) != len(set(x.lower() for x in inline)) and inline:
            warn("INLINE_TAG_DUP", f"{i}행: 같은 태그가 한 줄에 중복됩니다: {inline}")

    # 스타일 태그 점검
    style_tags = []
    if style.strip():
        style_tags = [t.strip() for t in re.split(r"[,;]", style) if t.strip()]
        low_tags = [t.lower() for t in style_tags]
        # 중복 (대소문자·하이픈·공백 변형까지 같은 태그로 본다: K-Pop == kpop)
        def _dup_key(t):
            return re.sub(r"[^0-9a-z가-힣]", "", t.lower())
        seen_keys = {}
        for t in style_tags:
            k = _dup_key(t)
            if k in seen_keys:
                err("STYLE_TAG_DUP", f"스타일 태그 중복: '{t}' ('{seen_keys[k]}'와 동일 태그)")
            else:
                seen_keys[k] = t
        # 충돌 (단어 경계 검사: 'female vocal' 안의 'male vocal' 오탐 방지)
        def _hit(patterns, tags=None):
            hits = []
            for pat in patterns:
                rx = re.compile(rf"(?<![A-Za-z가-힣]){re.escape(pat)}(?![A-Za-z가-힣])", re.IGNORECASE)
                if any(rx.search(t) for t in (low_tags if tags is None else tags)):
                    hits.append(pat)
            return hits
        # 'no vocals' 같은 부정 태그 안의 'vocals'를 보컬 지정으로 오인하지 않는다
        negation_rx = re.compile(r"(no\s+vocals?|no\s+singing|without\s+vocals|보컬\s*없음|무보컬)")
        vocal_side_tags = [t for t in low_tags if not negation_rx.search(t)]
        for set_a, set_b, msg in STYLE_CONFLICTS:
            hit_a = _hit(set_a)
            hit_b = _hit(set_b, vocal_side_tags) if "instrumental" in set_a else _hit(set_b)
            if hit_a and hit_b:
                err("STYLE_CONFLICT", f"스타일 태그 충돌: {msg} (감지: {hit_a} vs {hit_b})")
        if len(style) > SUNO_STYLE_CHAR_LIMIT:
            warn("STYLE_TOO_LONG", f"스타일 태그가 {len(style)}자로 깁니다 (권장 {SUNO_STYLE_CHAR_LIMIT}자 이하). 핵심 태그만 남기세요.")
        if len(style_tags) > 12:
            warn("STYLE_TOO_MANY", f"스타일 태그가 {len(style_tags)}개로 많습니다. 5~10개로 줄이면 반영률이 오릅니다.")
    else:
        warn("NO_STYLE", "스타일 태그가 입력되지 않았습니다. 장르/보컬/분위기 태그를 넣으세요.")

    # 5) 실존 아티스트 이름 언급
    haystack_lyrics = lyrics
    haystack_style = style or ""
    def _artist_pat(name, case_sensitive=False):
        flags = 0 if case_sensitive else re.IGNORECASE
        if name.isascii():
            # 영문 이름은 단어 경계로 검사해 부분 문자열 오탐 방지 (dive 안의 IVE 등)
            return re.compile(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", flags)
        return re.compile(re.escape(name), flags)

    for name in ARTIST_BLOCKLIST:
        # queen처럼 일반명사와 겹치는 이름은 가사에서 대문자 고유명사 표기일 때만 언급으로 본다
        lyrics_pat = _artist_pat(name, case_sensitive=name.lower() in COMMON_WORD_ARTISTS)
        if lyrics_pat.search(haystack_lyrics):
            err("ARTIST_MENTION", f"가사에 실존 아티스트 이름 '{name}'이(가) 언급되어 있습니다. Suno 제출 시 거부/차단 사유가 될 수 있습니다.")
        if _artist_pat(name).search(haystack_style):
            err("ARTIST_MENTION_STYLE", f"스타일 태그에 실존 아티스트 이름 '{name}'이(가) 포함되어 있습니다. 장르/분위기 묘사로 바꾸세요.")
    # "in the style of ..." 패턴
    for m in re.finditer(r"(in the style of|style of|like)\s+([A-Z][A-Za-z ]{2,30})", haystack_style):
        warn("STYLE_OF_PATTERN", f"'{m.group(0).strip()}' 패턴 감지 — 실존 아티스트 모방으로 해석될 수 있습니다.")

    # 길이 제한
    if len(lyrics) > SUNO_LYRICS_CHAR_LIMIT:
        warn("LYRICS_TOO_LONG", f"가사가 {len(lyrics)}자로 깁니다 (Suno 입력 한도 근처). 줄이거나 나눠 생성하세요.")

    stats = {
        "chars": len(lyrics),
        "lines": len([l for l in lyrics.splitlines() if l.strip()]),
        "sections": [(s[0], s[3]) for s in sections],
        "tag_counts": dict(counter),
        "chorus_count": chorus_count,
        "style_tags": style_tags,
        "long_lines": long_lines,
    }
    return issues, stats


def render_report(issues, stats, lyrics_name="lyrics"):
    errors = [i for i in issues if i[0] == "ERROR"]
    warns = [i for i in issues if i[0] == "WARN"]
    infos = [i for i in issues if i[0] == "INFO"]
    verdict = "FAIL (제출 불가)" if errors else ("PASS (경고 있음)" if warns else "PASS")
    lines = []
    lines.append("=" * 60)
    lines.append(f"Suno 사전 검수 리포트 — {lyrics_name}")
    lines.append("=" * 60)
    lines.append(f"판정: {verdict}  |  ERROR {len(errors)}건 / WARN {len(warns)}건 / INFO {len(infos)}건")
    lines.append(f"가사: {stats.get('chars', 0)}자, 비어있지 않은 줄 {stats.get('lines', 0)}줄")
    lines.append(f"구조 태그 분포: {stats.get('tag_counts', {})}")
    lines.append(f"후렴 횟수: {stats.get('chorus_count', 0)}회")
    lines.append(f"스타일 태그: {', '.join(stats.get('style_tags', [])) or '(없음)'}")
    lines.append("-" * 60)
    if not issues:
        lines.append("문제가 발견되지 않았습니다. Suno에 제출해도 좋습니다.")
    for level, code, msg in issues:
        mark = {"ERROR": "✗", "WARN": "!", "INFO": "·"}[level]
        lines.append(f"[{mark} {level}] ({code}) {msg}")
    lines.append("-" * 60)
    lines.append("종료 코드: 0=통과(ERROR 없음), 1=실패(ERROR 있음)")
    return "\n".join(lines), verdict


def main(argv=None):
    p = argparse.ArgumentParser(description="Suno 가사/스타일 사전 검수 게이트")
    p.add_argument("lyrics", help="가사 파일 경로 (또는 '-' 로 표준입력)")
    p.add_argument("--style", default="", help="스타일 태그 문자열 (예: 'k-pop, female vocal, upbeat')")
    p.add_argument("--style-file", default=None, help="스타일 태그가 담긴 파일")
    p.add_argument("--report", default=None, help="리포트를 저장할 파일 경로 (미지정 시 화면 출력만)")
    p.add_argument("--json", action="store_true", help="JSON 형식으로 출력")
    p.add_argument("--max-line-len", type=int, default=80, help="한 줄 최대 글자 수 (초과 시 ERROR, 기본 80)")
    p.add_argument("--warn-line-len", type=int, default=60, help="한 줄 권장 글자 수 (초과 시 WARN, 기본 60)")
    p.add_argument("--min-chorus", type=int, default=2, help="권장 최소 후렴 횟수 (기본 2)")
    p.add_argument("--strict", action="store_true", help="엄격 모드: 후렴 부족 등 일부 경고를 ERROR로 승격")
    args = p.parse_args(argv)

    if args.lyrics == "-":
        lyrics = sys.stdin.read()
        name = "stdin"
    else:
        path = Path(args.lyrics)
        if not path.exists():
            print(f"오류: 가사 파일을 찾을 수 없습니다: {path}", file=sys.stderr)
            return 2
        lyrics = path.read_text(encoding="utf-8")
        name = path.name

    style = args.style
    if args.style_file:
        sp = Path(args.style_file)
        if not sp.exists():
            print(f"오류: 스타일 파일을 찾을 수 없습니다: {sp}", file=sys.stderr)
            return 2
        style = sp.read_text(encoding="utf-8").strip()

    issues, stats = check(lyrics, style, args.max_line_len, args.warn_line_len, args.min_chorus, args.strict)
    errors = [i for i in issues if i[0] == "ERROR"]
    exit_code = 1 if errors else 0

    if args.json:
        payload = {
            "file": name,
            "verdict": "FAIL" if errors else "PASS",
            "exit_code": exit_code,
            "issues": [{"level": l, "code": c, "message": m} for l, c, m in issues],
            "stats": stats,
        }
        out = json.dumps(payload, ensure_ascii=False, indent=2)
        print(out)
        if args.report:
            Path(args.report).write_text(out, encoding="utf-8")
    else:
        report, _verdict = render_report(issues, stats, name)
        print(report)
        if args.report:
            Path(args.report).write_text(report + "\n", encoding="utf-8")
            print(f"\n리포트 저장: {args.report}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
