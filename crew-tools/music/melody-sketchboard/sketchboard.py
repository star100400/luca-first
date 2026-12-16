#!/usr/bin/env python3
"""sketchboard.py — 가사-멜로디 윤곽 스케치보드.

한국어 가사의 프로소디(음절 수·강세·행 길이·후렴 일관성)를 분석하고,
음절 단위 그리드에서 멜로디 윤곽을 그리는 HTML 에디터(Tone.js 재생)를 만들며,
윤곽 JSON으로부터 Suno 스타일 태그 제안과 가이드 MIDI를 내보낸다.

사용 예:
  python3 sketchboard.py analyze lyrics.txt
  python3 sketchboard.py analyze lyrics.txt --json -o analysis.json
  python3 sketchboard.py editor lyrics.txt -o sketch.html --json-out sketch.json
  python3 sketchboard.py export sketch.json --midi guide.mid --tags
  python3 sketchboard.py export sketch.json --midi guide.mid --tags-out tags.txt

MIDI는 mido가 설치돼 있으면 mido로, 없으면 표준 MIDI 파일(SMF) 바이너리를
직접 작성한다 (VLQ·MThd·MTrk·메타 이벤트 자체 구현).
"""
import argparse
import json
import re
import statistics
import struct
import sys
from collections import Counter
from pathlib import Path

try:  # 선택적 의존성
    import mido  # type: ignore
except Exception:  # pragma: no cover
    mido = None

VERSION = 1
TICKS_PER_QUARTER = 480

# --- 구조 태그 체계 (suno_checker.py와 동일 계열) ---
KNOWN_STRUCT_TAGS = {
    "intro", "verse", "pre-chorus", "prechorus", "chorus", "hook", "post-chorus",
    "bridge", "outro", "instrumental", "interlude", "break", "drop", "build",
    "refrain", "ending", "solo", "guitar solo", "piano solo",
}
STRUCT_TAG_RE = re.compile(r"^\s*\[([^\]]+)\]\s*$")
INLINE_STRUCT_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(.+)$")

DEFAULT_ENERGY = {
    "intro": 0.30, "verse": 0.45, "pre-chorus": 0.62, "prechorus": 0.62,
    "chorus": 0.85, "hook": 0.90, "post-chorus": 0.80, "bridge": 0.55,
    "outro": 0.35, "instrumental": 0.50, "interlude": 0.45, "break": 0.40,
    "drop": 0.95, "build": 0.70, "refrain": 0.80, "ending": 0.35,
    "solo": 0.65, "guitar solo": 0.65, "piano solo": 0.55,
}

SCALES = {
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
    "major_pentatonic": [0, 2, 4, 7, 9],
    "minor_pentatonic": [0, 3, 5, 7, 10],
}

# 행 길이 경고 기준 (음절 수)
LONG_LINE_SYL = 18        # 초과 시 WARN (호흡 단위로 나누기 권장)
VERY_LONG_LINE_SYL = 26   # 초과 시 ERROR 수준 경고
SHORT_LINE_SYL = 3        # 미만 시 WARN (추임새 행 제외)
INTERJECTIONS = {"와", "오", "예", "헤이", "hey", "yeah", "oh", "wow", "la", "라"}


class SketchError(ValueError):
    """사용자에게 보여줄 수 있는 입력 오류 (트레이스백 없이 처리)."""


def normalize_tag(raw: str) -> str:
    t = raw.strip().lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\([^)]*\)", "", t).strip()
    t = t.split(":")[0].strip()
    t = re.sub(r"\s*x\s*\d+$", "", t)
    t = re.sub(r"\s*\d+$", "", t)
    t = re.sub(r"^(final|last)\s+", "", t)
    t = re.sub(r"\s*\d+$", "", t)
    t = t.replace("pre chorus", "pre-chorus").replace("post chorus", "post-chorus")
    return t.strip()


def parse_sections(lyrics: str):
    """[(tag_raw, tag_base, [(line_no, text), ...], start_line_no), ...]"""
    sections = []
    current, buf, start_line = None, [], 1
    for i, line in enumerate(lyrics.splitlines(), 1):
        m = STRUCT_TAG_RE.match(line)
        inline_body = None
        if not m:
            mi = INLINE_STRUCT_RE.match(line)
            if mi and normalize_tag(mi.group(1)) in KNOWN_STRUCT_TAGS:
                m, inline_body = mi, mi.group(2)
        if m:
            if current is not None or any(t.strip() for _, t in buf):
                sections.append((current, normalize_tag(current) if current else None, buf, start_line))
            current = m.group(1).strip()
            buf = [(i, inline_body)] if inline_body is not None else []
            start_line = i
        else:
            buf.append((i, line))
    sections.append((current, normalize_tag(current) if current else None, buf, start_line))
    return [s for s in sections if not (s[0] is None and not any(t.strip() for _, t in s[2]))]


# --- 음절 분리 / 카운트 ---
_HANGUL = re.compile(r"[가-힣]")
_VOWELS = set("aeiouy")


def _is_hangul(ch: str) -> bool:
    return "가" <= ch <= "힣"


def _has_jongseong(ch: str) -> bool:
    return _is_hangul(ch) and (ord(ch) - 0xAC00) % 28 != 0


def split_english_syllables(word: str) -> list:
    """영단어 간이 음절 분리: 모음군 중심, 자음 1개는 다음 음절 onset, 말미 무음 e 처리."""
    w = word.lower()
    nuclei = []  # (start, end) 모음군 구간
    i = 0
    while i < len(w):
        if w[i] in _VOWELS:
            j = i
            while j < len(w) and w[j] in _VOWELS:
                j += 1
            nuclei.append((i, j))
            i = j
        else:
            i += 1
    if not nuclei:
        return [word] if word else []
    # 말미 무음 e: shine, love 등 (단, -le 형태 table은 유지)
    if len(nuclei) > 1 and w.endswith("e") and not w.endswith("le"):
        if nuclei[-1] == (len(w) - 1, len(w)):
            nuclei = nuclei[:-1]
    if len(nuclei) <= 1:
        return [word]
    bounds = [0]
    for k in range(len(nuclei) - 1):
        cons_start, cons_end = nuclei[k][1], nuclei[k + 1][0]
        n_cons = cons_end - cons_start
        # 자음 1개 -> 다음 음절로, 2개 이상 -> 첫 자음까지 앞 음절에
        bounds.append(cons_start + (1 if n_cons >= 2 else 0))
    bounds.append(len(w))
    parts = []
    for a, b in zip(bounds, bounds[1:]):
        if b > a:
            parts.append(word[a:b])
    return parts or [word]


def split_word_syllables(word: str) -> list:
    """단어(어절) 하나를 음절 토큰 목록으로. 한글은 글자=음절, 영문은 간이 분리."""
    cleaned = word.strip(".,!?~\"'()[]{}<>…·:;")
    if not cleaned:
        return []
    tokens, buf = [], ""
    def flush_buf():
        nonlocal buf
        if buf:
            if buf.isdigit():
                tokens.append(buf)
            else:
                tokens.extend(split_english_syllables(buf))
            buf = ""
    for ch in cleaned:
        if _is_hangul(ch):
            flush_buf()
            tokens.append(ch)
        elif ch.isalpha() or ch.isdigit():
            buf += ch
        else:
            flush_buf()
    flush_buf()
    return tokens


def split_line_syllables(text: str) -> list:
    """행 전체 음절 토큰 + 메타(word_initial, closed) 목록."""
    out = []
    for word in text.split():
        toks = split_word_syllables(word)
        for idx, tok in enumerate(toks):
            out.append({
                "text": tok,
                "word_initial": idx == 0,
                "closed": _has_jongseong(tok) if len(tok) == 1 else False,
                "hangul": bool(_HANGUL.search(tok)),
            })
    if out:
        out[-1]["line_final"] = True
    for s in out:
        s.setdefault("line_final", False)
    return out


def count_syllables(text: str) -> int:
    return len(split_line_syllables(text))


def estimate_stress(syllables: list) -> list:
    """간이 강세 추정 (0~1).

    규칙: 기본 0.35 / 어절 첫 음절 +0.35 (한국어 어절 강세·영어 단어 강세 근사)
    / 받침 있는 음절 +0.15 (무거운 음절) / 행 끝 음절 +0.25 (종결 길이).
    """
    scores = []
    for s in syllables:
        v = 0.35
        if s["word_initial"]:
            v += 0.35
        if s["closed"]:
            v += 0.15
        if s["line_final"]:
            v += 0.25
        scores.append(round(min(v, 1.0), 2))
    return scores


def stress_pattern(scores: list) -> str:
    return "".join("S" if v >= 0.75 else ("s" if v >= 0.5 else "w") for v in scores)


# --- 프로소디 분석 ---
def analyze_lyrics(lyrics: str) -> dict:
    if lyrics is None or not str(lyrics).strip():
        raise SketchError("가사가 비어 있습니다. 가사 텍스트를 입력하세요.")
    sections_raw = parse_sections(str(lyrics))
    if not any(any(t.strip() for _, t in s[2]) for s in sections_raw):
        raise SketchError("구조 태그만 있고 실제 가사 내용이 없습니다.")

    warnings = []
    def warn(level, code, line_no, msg):
        warnings.append({"level": level, "code": code, "line": line_no, "message": msg})

    if not any(s[0] for s in sections_raw):
        warn("WARN", "NO_STRUCT_TAGS", None, "구조 태그([Verse], [Chorus] 등)가 없습니다. 구간을 나눠 보세요.")

    sections = []
    total_syl = 0
    for tag_raw, tag_base, lines, start_line in sections_raw:
        if tag_raw and tag_base not in KNOWN_STRUCT_TAGS:
            warn("WARN", "UNKNOWN_TAG", start_line, f"알 수 없는 구조 태그 '[{tag_raw}]' — Suno가 무시할 수 있습니다.")
        sec_lines = []
        for line_no, text in lines:
            t = text.strip()
            if not t:
                continue
            syls = split_line_syllables(t)
            scores = estimate_stress(syls)
            n = len(syls)
            total_syl += n
            lw = []
            if n > VERY_LONG_LINE_SYL:
                lw.append(("ERROR", "VERY_LONG_LINE", f"{n}음절 — 한 호흡으로 부르기 어렵습니다. 행을 나누세요."))
            elif n > LONG_LINE_SYL:
                lw.append(("WARN", "LONG_LINE", f"{n}음절 — 긴 행입니다. 호흡 단위로 나눌지 검토하세요."))
            if 0 < n < SHORT_LINE_SYL and t.rstrip("!.~").lower() not in INTERJECTIONS:
                lw.append(("WARN", "SHORT_LINE", f"{n}음절 — 너무 짧은 행입니다. 앞뒤 행과 합치거나 늘려 보세요."))
            for level, code, msg in lw:
                warn(level, code, line_no, f"{line_no}행: {msg}")
            sec_lines.append({
                "line_no": line_no, "text": t, "syllable_count": n,
                "syllables": [s["text"] for s in syls],
                "stress": scores, "stress_pattern": stress_pattern(scores),
                "warnings": [c for _, c, _ in lw],
            })
        # 구간 내 행 길이 편차
        counts = [l["syllable_count"] for l in sec_lines]
        if len(counts) >= 3:
            med = statistics.median(counts)
            if med > 0:
                for l in sec_lines:
                    if abs(l["syllable_count"] - med) / med > 0.45:
                        warn("WARN", "INCONSISTENT_LINE_LENGTH", l["line_no"],
                             f"{l['line_no']}행: {l['syllable_count']}음절 — 구간 중앙값({med:g})과 차이가 큽니다. 멜로디 반복이 어려울 수 있습니다.")
                        l["warnings"].append("INCONSISTENT_LINE_LENGTH")
        sections.append({
            "tag": tag_raw, "tag_base": tag_base, "start_line": start_line,
            "energy_default": DEFAULT_ENERGY.get(tag_base or "", 0.5),
            "lines": sec_lines,
            "syllable_total": sum(counts),
        })

    # 후렴 반복 일관성
    choruses = [s for s in sections if s["tag_base"] in ("chorus", "hook")]
    chorus_info = {"count": len(choruses), "consistent": None, "detail": ""}
    if len(choruses) >= 2:
        seqs = [[l["syllable_count"] for l in s["lines"]] for s in choruses]
        first = seqs[0]
        consistent = all(len(s) == len(first) and all(abs(a - b) <= 2 for a, b in zip(s, first)) for s in seqs[1:])
        chorus_info["consistent"] = consistent
        chorus_info["detail"] = "행별 음절 수 패턴: " + " / ".join(str(s) for s in seqs)
        if consistent:
            warn("INFO", "CHORUS_CONSISTENT", None, "후렴 행별 음절 수 패턴이 일관됩니다. 같은 멜로디 반복에 좋습니다.")
        else:
            warn("WARN", "CHORUS_INCONSISTENT", None,
                 "후렴마다 행 수/음절 수가 다릅니다. 후렴 멜로디를 반복하려면 음절 패턴을 맞추세요. " + chorus_info["detail"])
    elif len(choruses) == 1:
        warn("WARN", "CHORUS_SINGLE", None, "후렴이 1회뿐입니다. 반복하면 곡이 더 잘 잡힙니다.")

    tag_counts = dict(Counter(s["tag_base"] for s in sections if s["tag_base"]))
    return {
        "version": VERSION,
        "sections": sections,
        "warnings": warnings,
        "summary": {
            "total_syllables": total_syl,
            "total_lines": sum(len(s["lines"]) for s in sections),
            "section_counts": tag_counts,
            "chorus": chorus_info,
            "warning_counts": dict(Counter(w["level"] for w in warnings)),
        },
    }


def render_analysis_text(analysis: dict) -> str:
    out = ["=" * 60, "가사 프로소디 분석 — 멜로디 윤곽 스케치보드", "=" * 60]
    s = analysis["summary"]
    out.append(f"총 {s['total_lines']}행 / {s['total_syllables']}음절 | 구간: {s['section_counts']}")
    out.append(f"후렴: {s['chorus']['count']}회, 일관성: {s['chorus']['consistent']}")
    out.append("-" * 60)
    for sec in analysis["sections"]:
        out.append(f"[{sec['tag'] or '무태그'}] (에너지 기본값 {sec['energy_default']:.2f}, {sec['syllable_total']}음절)")
        for l in sec["lines"]:
            mark = " !" if l["warnings"] else ""
            out.append(f"  {l['line_no']:>3}행 {l['syllable_count']:>2}음절 {l['stress_pattern']:<28} {l['text']}{mark}")
    out.append("-" * 60)
    if analysis["warnings"]:
        for w in analysis["warnings"]:
            out.append(f"[{w['level']}] ({w['code']}) {w['message']}")
    else:
        out.append("경고가 없습니다. 멜로디를 얹기 좋은 가사입니다.")
    return "\n".join(out)


# --- 멜로디 윤곽 기본 생성 ---
def scale_degrees(root_midi: int, scale_name: str, octaves: int = 2) -> list:
    steps = SCALES.get(scale_name, SCALES["major"])
    notes = []
    for octv in range(octaves + 1):
        for st in steps:
            n = root_midi + octv * 12 + st
            if n <= root_midi + octaves * 12:
                notes.append(n)
    return notes


def snap_to_scale(midi: int, root_midi: int, scale_name: str) -> int:
    steps = set(SCALES.get(scale_name, SCALES["major"]))
    best = min(range(max(0, midi - 6), min(127, midi + 6) + 1),
               key=lambda n: (abs(n - midi) if (n - root_midi) % 12 in steps else 99, abs(n - midi)))
    return best


def build_sketch(analysis: dict, title: str = "untitled", tempo_bpm: int = 100,
                 root_midi: int = 60, scale_name: str = "major") -> dict:
    """분석 결과에 기본 멜로디 윤곽(강세·에너지 기반 아치형)과 에너지 곡선을 얹는다."""
    if scale_name not in SCALES:
        raise SketchError(f"알 수 없는 스케일: {scale_name} (가능: {', '.join(SCALES)})")
    degrees = scale_degrees(root_midi, scale_name)
    sections = []
    for sec in analysis["sections"]:
        energy = float(sec["energy_default"])
        # 구간 기본 음역: 에너지가 높을수록 높은 도수에서 시작
        base_deg = int(round(2 + energy * 4))
        lines = []
        for l in sec["lines"]:
            n = l["syllable_count"]
            syls = []
            for i, (tok, st) in enumerate(zip(l["syllables"], l["stress"])):
                # 아치형 윤곽: 행 중간에서 정점, 끝에서 하강 + 강세 음절 상승
                arc = 0
                if n > 1:
                    pos = i / (n - 1)
                    arc = round(2.2 * (1 - abs(pos - 0.55) * 2)) if pos <= 0.55 else round(2.2 * (1 - (pos - 0.55) * 2.2))
                deg = base_deg + arc + (1 if st >= 0.75 else 0) - (1 if i == n - 1 else 0)
                deg = max(0, min(len(degrees) - 1, deg))
                syls.append({
                    "text": tok, "midi": degrees[deg], "stress": st,
                    "duration_beats": 2.0 if i == n - 1 else 1.0,
                    "rest": False,
                })
            lines.append({"line_no": l["line_no"], "text": l["text"], "syllables": syls})
        sections.append({
            "tag": sec["tag"], "tag_base": sec["tag_base"],
            "energy": round(energy, 2), "lines": lines,
        })
    return {
        "version": VERSION, "title": title, "tempo_bpm": int(tempo_bpm),
        "key": {"root_midi": int(root_midi), "scale": scale_name},
        "sections": sections,
    }


def flatten_notes(sketch: dict) -> list:
    """[(section_idx, line_idx, syl_idx, syllable_dict, section_dict), ...]"""
    out = []
    for si, sec in enumerate(sketch.get("sections", [])):
        for li, line in enumerate(sec.get("lines", [])):
            for yi, syl in enumerate(line.get("syllables", [])):
                out.append((si, li, yi, syl, sec))
    return out


def validate_sketch(sketch) -> dict:
    """윤곽 JSON 검증·정규화. 깨진 입력은 SketchError, 범위 밖 음높이는 클램프+기록."""
    if not isinstance(sketch, dict):
        raise SketchError("윤곽 JSON의 최상위 구조가 객체가 아닙니다.")
    if "sections" not in sketch or not isinstance(sketch["sections"], list):
        raise SketchError("윤곽 JSON에 sections 배열이 없습니다.")
    notes_clamped = 0
    total = 0
    for sec in sketch["sections"]:
        if not isinstance(sec, dict) or not isinstance(sec.get("lines"), list):
            raise SketchError("구간(section) 구조가 잘못됐습니다: lines 배열이 필요합니다.")
        e = sec.get("energy", 0.5)
        if not isinstance(e, (int, float)):
            raise SketchError("구간 energy는 숫자여야 합니다.")
        sec["energy"] = max(0.0, min(1.0, float(e)))
        for line in sec["lines"]:
            if not isinstance(line, dict) or not isinstance(line.get("syllables"), list):
                raise SketchError("행(line) 구조가 잘못됐습니다: syllables 배열이 필요합니다.")
            for syl in line["syllables"]:
                if not isinstance(syl, dict) or "text" not in syl:
                    raise SketchError("음절(syllable) 구조가 잘못됐습니다: text가 필요합니다.")
                midi = syl.get("midi", 60)
                if not isinstance(midi, (int, float)):
                    raise SketchError(f"음절 '{syl.get('text')}'의 midi가 숫자가 아닙니다.")
                clamped = max(0, min(127, int(round(midi))))
                if clamped != midi:
                    notes_clamped += 1
                syl["midi"] = clamped
                syl["rest"] = bool(syl.get("rest", False))
                d = syl.get("duration_beats", 1.0)
                syl["duration_beats"] = float(d) if isinstance(d, (int, float)) and d > 0 else 1.0
                syl["stress"] = float(syl.get("stress", 0.5)) if isinstance(syl.get("stress", 0.5), (int, float)) else 0.5
                total += 1
    if total == 0:
        raise SketchError("윤곽 JSON에 음절이 하나도 없습니다.")
    tempo = sketch.get("tempo_bpm", 100)
    sketch["tempo_bpm"] = int(tempo) if isinstance(tempo, (int, float)) and 30 <= tempo <= 300 else 100
    sketch.setdefault("version", VERSION)
    sketch.setdefault("title", "untitled")
    sketch.setdefault("key", {"root_midi": 60, "scale": "major"})
    sketch["_clamped_notes"] = notes_clamped
    return sketch


def load_sketch_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise SketchError(f"윤곽 JSON 파싱 실패: {e.msg} (행 {e.lineno}, 열 {e.colno})")
    return validate_sketch(data)


def sketch_to_json(sketch: dict) -> str:
    clean = {k: v for k, v in sketch.items() if not k.startswith("_")}
    return json.dumps(clean, ensure_ascii=False, indent=2)


# --- Suno 스타일 태그 제안 ---
def _energy_word(e: float) -> str:
    if e >= 0.85: return "explosive high energy"
    if e >= 0.65: return "energetic"
    if e >= 0.45: return "warm mid-tempo energy"
    if e >= 0.25: return "soft and gentle"
    return "quiet and intimate"


def suggest_suno_tags(sketch: dict) -> dict:
    sketch = validate_sketch(json.loads(sketch_to_json(sketch)))
    notes = [s for _, _, _, s, _ in flatten_notes(sketch) if not s["rest"]]
    energies = [float(sec.get("energy", 0.5)) for sec in sketch["sections"]]
    midis = [s["midi"] for s in notes]
    tags, rationale = [], []

    avg_e = statistics.mean(energies) if energies else 0.5
    max_e = max(energies) if energies else 0.5
    e_range = (max(energies) - min(energies)) if energies else 0.0
    tempo = sketch["tempo_bpm"]
    # 평균만이 아니라 피크(후렴) 에너지도 본다: 벌스가 낮아도 후렴이 폭발하면 고에너지 곡이다
    chorus_e = max((float(s.get("energy", 0.5)) for s in sketch["sections"]
                    if (s.get("tag_base") or "") in ("chorus", "hook")), default=max_e)
    if avg_e >= 0.65 or chorus_e >= 0.85:
        tags += ["high energy", "anthemic", "powerful vocal"]
        rationale.append(f"평균 에너지 {avg_e:.2f}, 후렴 피크 {chorus_e:.2f} — 고에너지 곡")
    elif avg_e <= 0.4 and max_e <= 0.5:
        tags += ["soft", "intimate", "mellow vocal"]
        rationale.append(f"평균 에너지 {avg_e:.2f}, 피크 {max_e:.2f} — 잔잔한 곡")
    else:
        tags += ["warm", "emotional vocal"]
        rationale.append(f"평균 에너지 {avg_e:.2f}, 피크 {max_e:.2f} — 중간 에너지 곡")
    if e_range >= 0.35:
        tags.append("dynamic build-up")
        rationale.append(f"에너지 낙차 {e_range:.2f} — 구간 대비가 큼 (빌드업형)")
    if tempo >= 125:
        tags.append("upbeat fast tempo")
    elif tempo <= 80:
        tags.append("slow ballad tempo")
    else:
        tags.append("mid-tempo")
    rationale.append(f"템포 {tempo} BPM")

    if midis:
        span = max(midis) - min(midis)
        leaps = [abs(b - a) for a, b in zip(midis, midis[1:])]
        stepwise = (sum(1 for x in leaps if x <= 2) / len(leaps)) if leaps else 1.0
        avg_leap = statistics.mean(leaps) if leaps else 0.0
        if span >= 12:
            tags += ["wide vocal range", "soaring melody"]
            rationale.append(f"음역 {span}반음 — 넓은 음역/솟구치는 멜로디")
        elif span <= 7:
            tags.append("narrow singable range")
            rationale.append(f"음역 {span}반음 — 좁고 부르기 쉬운 음역")
        if stepwise >= 0.7:
            tags.append("stepwise singable melody")
            rationale.append(f"순차 진행 비율 {stepwise:.0%} — 따라 부르기 쉬움")
        elif avg_leap >= 3.5:
            tags.append("dynamic melodic leaps")
            rationale.append(f"평균 도약 {avg_leap:.1f}반음 — 도약이 많은 멜로디")
    else:
        span, stepwise, avg_leap = 0, 0.0, 0.0

    # 구간별 메타태그 제안
    metatags = []
    for sec in sketch["sections"]:
        label = sec.get("tag") or "Section"
        e = float(sec.get("energy", 0.5))
        sec_midis = [s["midi"] for l in sec["lines"] for s in l["syllables"] if not s["rest"]]
        desc = [_energy_word(e)]
        if sec_midis and max(sec_midis) - min(sec_midis) >= 9:
            desc.append("soaring melody")
        if (sec.get("tag_base") or "") in ("chorus", "hook") and e >= 0.7:
            desc.append("sing-along chorus")
        metatags.append(f"[{label}: {', '.join(desc)}]")

    # 중복 제거 (순서 유지)
    seen, uniq = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t); uniq.append(t)
    return {
        "style_tags": uniq,
        "style_string": ", ".join(uniq),
        "section_metatags": metatags,
        "rationale": rationale,
        "stats": {
            "avg_energy": round(avg_e, 3), "max_energy": round(max_e, 3),
            "energy_range": round(e_range, 3), "tempo_bpm": tempo,
            "pitch_span_semitones": span, "stepwise_ratio": round(stepwise, 3),
            "avg_leap": round(avg_leap, 2), "note_count": len(notes),
        },
    }


# --- MIDI 작성 (자체 SMF 구현 + mido 선택) ---
def _vlq(n: int) -> bytes:
    if n < 0:
        raise ValueError("VLQ는 음수를 인코딩할 수 없습니다")
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _meta(mtype: int, data: bytes) -> bytes:
    return bytes([0xFF, mtype]) + _vlq(len(data)) + data


def _track_bytes(events) -> bytes:
    """events: [(abs_tick, bytes), ...] -> MTrk 청크 (델타 변환)."""
    events = sorted(events, key=lambda e: e[0])
    body, last = b"", 0
    for tick, payload in events:
        body += _vlq(tick - last) + payload
        last = tick
    body += _vlq(0) + _meta(0x2F, b"")
    return b"MTrk" + struct.pack(">I", len(body)) + body


def write_midi_own(sketch: dict, path) -> dict:
    sketch = validate_sketch(json.loads(sketch_to_json(sketch)))
    tempo = sketch["tempo_bpm"]
    mpqn = int(60_000_000 / tempo)
    conductor = [
        (0, _meta(0x03, b"Melody Sketchboard Guide")),
        (0, _meta(0x51, mpqn.to_bytes(3, "big"))),
        (0, _meta(0x58, bytes([4, 2, 24, 8]))),  # 4/4
    ]
    melody = [(0, bytes([0xC0, 52]))]  # program 52: choir aahs (가이드 보컬)
    tick = 0
    note_count = 0
    for _, _, _, syl, sec in flatten_notes(sketch):
        dur = int(round(syl["duration_beats"] * TICKS_PER_QUARTER))
        if syl["rest"]:
            tick += dur
            continue
        vel = int(max(40, min(120, 55 + syl["stress"] * 35 + float(sec.get("energy", 0.5)) * 30)))
        lyric = syl["text"].encode("utf-8")
        melody.append((tick, _meta(0x05, lyric)))
        melody.append((tick, bytes([0x90, syl["midi"], vel])))
        melody.append((tick + dur - 10, bytes([0x80, syl["midi"], 0])))
        tick += dur
        note_count += 1
    header = b"MThd" + struct.pack(">IHHH", 6, 1, 2, TICKS_PER_QUARTER)
    data = header + _track_bytes(conductor) + _track_bytes(melody)
    Path(path).write_bytes(data)
    return {"path": str(path), "bytes": len(data), "notes": note_count, "engine": "own-smf"}


def write_midi_mido(sketch: dict, path) -> dict:  # pragma: no cover - mido 설치 환경용
    sketch = validate_sketch(json.loads(sketch_to_json(sketch)))
    mid = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_QUARTER)
    t0 = mido.MidiTrack(); mid.tracks.append(t0)
    t0.append(mido.MetaMessage("track_name", name="Melody Sketchboard Guide", time=0))
    t0.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(sketch["tempo_bpm"]), time=0))
    t0.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    t1 = mido.MidiTrack(); mid.tracks.append(t1)
    t1.append(mido.Message("program_change", program=52, time=0))
    note_count, pending = 0, 0
    for _, _, _, syl, sec in flatten_notes(sketch):
        dur = int(round(syl["duration_beats"] * TICKS_PER_QUARTER))
        if syl["rest"]:
            pending += dur
            continue
        vel = int(max(40, min(120, 55 + syl["stress"] * 35 + float(sec.get("energy", 0.5)) * 30)))
        t1.append(mido.MetaMessage("lyrics", text=syl["text"], time=pending))
        t1.append(mido.Message("note_on", note=syl["midi"], velocity=vel, time=0))
        t1.append(mido.Message("note_off", note=syl["midi"], velocity=0, time=dur - 10))
        pending = 10
        note_count += 1
    mid.save(str(path))
    return {"path": str(path), "bytes": Path(path).stat().st_size, "notes": note_count, "engine": "mido"}


def write_midi(sketch: dict, path) -> dict:
    if mido is not None:
        return write_midi_mido(sketch, path)
    return write_midi_own(sketch, path)


def parse_midi_summary(path) -> dict:
    """MIDI 파일 구조 파싱 검증: 헤더/트랙/노트/템포/가사 메타를 센다."""
    data = Path(path).read_bytes()
    if len(data) < 14 or data[:4] != b"MThd":
        raise SketchError("MIDI 헤더(MThd)가 없습니다.")
    hlen, fmt, ntrks, division = struct.unpack(">IHHH", data[4:14])
    if hlen != 6:
        raise SketchError(f"MIDI 헤더 길이가 6이 아닙니다: {hlen}")
    pos = 8 + hlen
    def read_vlq(p):
        val = 0
        while True:
            if p >= len(data):
                raise SketchError("MIDI 데이터가 중간에 끊겼습니다 (VLQ).")
            b = data[p]; p += 1
            val = (val << 7) | (b & 0x7F)
            if not (b & 0x80):
                return val, p
    tracks, total_notes, tempos, lyrics = 0, 0, [], []
    while pos < len(data):
        if data[pos:pos + 4] != b"MTrk":
            raise SketchError(f"트랙 청크(MTrk)를 찾지 못했습니다 (오프셋 {pos}).")
        tlen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        end = pos + 8 + tlen
        if end > len(data):
            raise SketchError("트랙 길이가 파일 크기를 초과합니다.")
        p, running, notes = pos + 8, None, 0
        while p < end:
            _, p = read_vlq(p)
            if p >= end:
                break
            status = data[p]
            if status == 0xFF:
                mtype = data[p + 1]
                mlen, p2 = read_vlq(p + 2)
                payload = data[p2:p2 + mlen]
                if mtype == 0x51 and mlen == 3:
                    tempos.append(int.from_bytes(payload, "big"))
                if mtype == 0x05:
                    lyrics.append(payload.decode("utf-8", "replace"))
                p = p2 + mlen
                running = None
            elif status in (0xF0, 0xF7):
                mlen, p2 = read_vlq(p + 1)
                p = p2 + mlen
                running = None
            else:
                if status & 0x80:
                    running = status
                    p += 1
                if running is None:
                    raise SketchError("MIDI 러닝 스테이터스가 깨졌습니다.")
                kind = running & 0xF0
                nbytes = 1 if kind in (0xC0, 0xD0) else 2
                d1 = data[p]
                d2 = data[p + 1] if nbytes == 2 else 0
                if kind == 0x90 and d2 > 0:
                    notes += 1
                p += nbytes
        if p != end:
            raise SketchError(f"트랙 파싱 위치가 어긋났습니다 (p={p}, end={end}).")
        tracks += 1
        total_notes += notes
        pos = end
    if tracks != ntrks:
        raise SketchError(f"헤더 트랙 수({ntrks})와 실제 트랙 수({tracks})가 다릅니다.")
    return {
        "format": fmt, "tracks": tracks, "division": division,
        "notes": total_notes, "tempos_mpqn": tempos,
        "tempo_bpm": round(60_000_000 / tempos[0], 1) if tempos else None,
        "lyrics": lyrics, "bytes": len(data),
    }


# --- HTML 에디터 ---
def build_editor_html(sketch: dict) -> str:
    sketch = validate_sketch(json.loads(sketch_to_json(sketch)))
    data_json = sketch_to_json(sketch).replace("</", "<\\/")
    root = sketch["key"]["root_midi"]
    pitches = scale_degrees(root, sketch["key"]["scale"])
    pitch_json = json.dumps(list(reversed(pitches)))
    title = re.sub(r"[<>]", "", str(sketch.get("title", "untitled")))
    return _EDITOR_TEMPLATE.replace("__TITLE__", title).replace("__SKETCH_JSON__", data_json).replace("__PITCHES__", pitch_json)


_EDITOR_TEMPLATE = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>멜로디 윤곽 스케치보드 — __TITLE__</title>
<script src="https://cdn.jsdelivr.net/npm/tone@15.0.4/build/Tone.js"></script>
<style>
 body{font-family:system-ui,'Malgun Gothic',sans-serif;background:#14161f;color:#e8eaf2;margin:0;padding:16px}
 h1{font-size:20px} .bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:10px 0}
 button,input,select,textarea{background:#23263a;color:#e8eaf2;border:1px solid #3a3f5c;border-radius:8px;padding:6px 10px}
 button{cursor:pointer} button:hover{background:#2e3350}
 #gridwrap{overflow-x:auto;background:#1b1e2e;border-radius:12px;padding:10px}
 table{border-collapse:collapse} td,th{border:1px solid #2c3050;min-width:30px;height:24px;text-align:center;font-size:12px;user-select:none}
 td.cell{cursor:pointer} td.cell.on{background:#5b8cff;color:#fff;font-weight:700}
 td.cell.playing{outline:2px solid #ffd166;outline-offset:-2px}
 td.restcell{background:#2a2438;color:#8a7fa8}
 th.syl{background:#262a44;white-space:nowrap} th.sec{background:#3d2c5c;text-align:left;padding-left:6px}
 .stress{color:#ffd166;font-size:10px} .energy-row{display:flex;gap:10px;align-items:center;margin:4px 0}
 #energyCanvas{background:#1b1e2e;border-radius:12px;cursor:ns-resize}
 textarea{width:100%;height:110px} .hint{color:#9aa3c0;font-size:12px}
</style>
</head>
<body>
<h1>⭐ 멜로디 윤곽 스케치보드 — __TITLE__</h1>
<p class="hint">셀을 클릭/드래그해 음높이를 지정하세요. Alt+클릭 또는 '쉼표 모드'로 쉼표를 찍습니다. 강세 음절은 노란 점(●)으로 표시됩니다.</p>
<div class="bar">
 <button id="playBtn">▶ 재생</button>
 <button id="stopBtn">■ 정지</button>
 <label>템포 <input id="tempo" type="number" min="40" max="220" style="width:64px"> BPM</label>
 <label><input id="restMode" type="checkbox"> 쉼표 모드</label>
 <button id="snapBtn">스케일에 맞추기</button>
 <button id="clearBtn">윤곽 초기화</button>
 <button id="exportBtn">JSON 내보내기</button>
 <label>JSON 가져오기 <input id="importFile" type="file" accept=".json,application/json"></label>
</div>
<div id="gridwrap"><table id="grid"></table></div>
<h2>에너지 곡선 타임라인</h2>
<p class="hint">구간별 에너지를 슬라이더나 곡선 점 드래그로 조절하세요. 에너지가 높을수록 재생 음량이 커지고, 내보낸 태그 제안에 반영됩니다.</p>
<canvas id="energyCanvas" width="900" height="160"></canvas>
<div id="energyControls"></div>
<h2>윤곽 JSON</h2>
<textarea id="jsonBox" aria-label="윤곽 JSON"></textarea>
<div class="bar"><button id="applyJsonBtn">JSON 적용</button><button id="copyJsonBtn">JSON 복사</button></div>
<script>
let sketch = __SKETCH_JSON__;
const PITCHES = __PITCHES__;
const NOTE_NAMES = ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"];
const noteName = m => NOTE_NAMES[m % 12] + (Math.floor(m / 12) - 1);
let flat = [], synth = null, timers = [], painting = false, paintRest = false;
function rebuildFlat(){ flat = []; sketch.sections.forEach((sec,si)=>sec.lines.forEach((line,li)=>line.syllables.forEach((syl,yi)=>flat.push({si,li,yi,syl,sec})))); }
function render(){
 rebuildFlat();
 document.getElementById("tempo").value = sketch.tempo_bpm;
 const t = document.getElementById("grid"); t.innerHTML = "";
 const head = document.createElement("tr");
 head.innerHTML = "<th>음높이\\\\음절</th>" + flat.map(f=>{
   const secStart = (f.li===0 && f.yi===0) ? `<div>[${f.sec.tag||"구간"}]</div>` : "";
   const dot = f.syl.stress >= 0.75 ? '<span class="stress">●</span>' : "";
   return `<th class="syl">${secStart}${f.syl.text}${dot}</th>`;}).join("");
 t.appendChild(head);
 PITCHES.forEach(p=>{
   const tr = document.createElement("tr");
   tr.innerHTML = `<th>${noteName(p)} (${p})</th>`;
   flat.forEach((f,ci)=>{
     const td = document.createElement("td"); td.className = "cell"; td.dataset.col = ci; td.dataset.pitch = p;
     if (!f.syl.rest && f.syl.midi === p){ td.classList.add("on"); td.textContent = "♪"; }
     if (f.syl.rest && p === PITCHES[PITCHES.length-1]){ td.classList.add("restcell"); td.textContent = "쉼"; }
     td.addEventListener("mousedown", ev=>{ painting = true; paintRest = document.getElementById("restMode").checked || ev.altKey; applyCell(ci,p); });
     td.addEventListener("mouseenter", ()=>{ if (painting) applyCell(ci,p); });
     tr.appendChild(td);
   });
   t.appendChild(tr);
 });
 renderEnergy(); syncJson();
}
document.addEventListener("mouseup", ()=> painting = false);
function applyCell(ci,p){
 const f = flat[ci];
 if (paintRest){ f.syl.rest = true; }
 else { f.syl.rest = false; f.syl.midi = p; previewNote(p); }
 render();
}
function renderEnergy(){
 const box = document.getElementById("energyControls"); box.innerHTML = "";
 sketch.sections.forEach((sec,si)=>{
   const row = document.createElement("div"); row.className = "energy-row";
   row.innerHTML = `<span style="min-width:130px">[${sec.tag||"구간"}]</span>`;
   const r = document.createElement("input"); r.type = "range"; r.min = 0; r.max = 100; r.value = Math.round(sec.energy*100); r.style.flex = "1";
   const v = document.createElement("span"); v.textContent = r.value + "%";
   r.addEventListener("input", ()=>{ sec.energy = r.value/100; v.textContent = r.value + "%"; drawEnergy(); syncJson(); });
   row.appendChild(r); row.appendChild(v); box.appendChild(row);
 });
 drawEnergy();
}
function drawEnergy(){
 const c = document.getElementById("energyCanvas"), ctx = c.getContext("2d");
 ctx.clearRect(0,0,c.width,c.height);
 ctx.strokeStyle = "#3a3f5c"; ctx.beginPath(); ctx.moveTo(30,10); ctx.lineTo(30,140); ctx.lineTo(c.width-10,140); ctx.stroke();
 const n = sketch.sections.length; if (!n) return;
 const xs = sketch.sections.map((_,i)=> 40 + i*(c.width-60)/Math.max(1,n-1));
 ctx.strokeStyle = "#5b8cff"; ctx.lineWidth = 2; ctx.beginPath();
 sketch.sections.forEach((sec,i)=>{ const y = 140 - sec.energy*125; i===0 ? ctx.moveTo(xs[i],y) : ctx.lineTo(xs[i],y); });
 ctx.stroke();
 sketch.sections.forEach((sec,i)=>{ const y = 140 - sec.energy*125; ctx.fillStyle = "#ffd166"; ctx.beginPath(); ctx.arc(xs[i],y,6,0,7); ctx.fill(); ctx.fillStyle = "#e8eaf2"; ctx.fillText(sec.tag||"", xs[i]-18, 155); });
 c._xs = xs;
}
let dragEnergy = -1;
const ec = document.getElementById("energyCanvas");
ec.addEventListener("mousedown", ev=>{ const r = ec.getBoundingClientRect(); const x = ev.clientX - r.left;
 (ec._xs||[]).forEach((px,i)=>{ if (Math.abs(px-x) < 18) dragEnergy = i; }); });
ec.addEventListener("mousemove", ev=>{ if (dragEnergy < 0) return; const r = ec.getBoundingClientRect();
 const y = ev.clientY - r.top; sketch.sections[dragEnergy].energy = Math.max(0, Math.min(1, (140-y)/125)); renderEnergy(); syncJson(); });
document.addEventListener("mouseup", ()=> dragEnergy = -1);
function syncJson(){ document.getElementById("jsonBox").value = JSON.stringify(sketch, null, 2); }
async function ensureSynth(){ await Tone.start(); if (!synth) synth = new Tone.Synth({oscillator:{type:"triangle"}}).toDestination(); }
async function previewNote(p){ try{ await ensureSynth(); synth.triggerAttackRelease(Tone.Frequency(p,"midi"), "16n"); }catch(e){} }
async function play(){
 await ensureSynth(); stop();
 sketch.tempo_bpm = parseInt(document.getElementById("tempo").value) || 100;
 const spb = 60 / sketch.tempo_bpm; let t = Tone.now() + 0.1; let elapsed = 0;
 flat.forEach((f,ci)=>{
   const dur = (f.syl.duration_beats || 1) * spb;
   if (!f.syl.rest){ synth.volume.value = -14 + (f.sec.energy||0.5)*10; synth.triggerAttackRelease(Tone.Frequency(f.syl.midi,"midi"), dur*0.92, t); }
   const ms = elapsed*1000; elapsed += dur;
   timers.push(setTimeout(()=>{ document.querySelectorAll("td.playing").forEach(e=>e.classList.remove("playing"));
     document.querySelectorAll(`td[data-col="${ci}"]`).forEach(e=>e.classList.add("playing")); }, ms));
   t += dur;
 });
 timers.push(setTimeout(stop, elapsed*1000 + 200));
}
function stop(){ timers.forEach(clearTimeout); timers = []; if (synth) synth.triggerRelease();
 document.querySelectorAll("td.playing").forEach(e=>e.classList.remove("playing")); }
document.getElementById("playBtn").addEventListener("click", play);
document.getElementById("stopBtn").addEventListener("click", stop);
document.getElementById("tempo").addEventListener("change", e=>{ sketch.tempo_bpm = parseInt(e.target.value)||100; syncJson(); });
document.getElementById("snapBtn").addEventListener("click", ()=>{
 const steps = {major:[0,2,4,5,7,9,11],minor:[0,2,3,5,7,8,10],major_pentatonic:[0,2,4,7,9],minor_pentatonic:[0,3,5,7,10]}[sketch.key.scale] || [0,2,4,5,7,9,11];
 flat.forEach(f=>{ if (!f.syl.rest){ let best=f.syl.midi, bd=99; for (let n=f.syl.midi-6;n<=f.syl.midi+6;n++){ if (steps.includes(((n-sketch.key.root_midi)%12+12)%12) && Math.abs(n-f.syl.midi)<bd){bd=Math.abs(n-f.syl.midi);best=n;} } f.syl.midi=best; } });
 render(); });
document.getElementById("clearBtn").addEventListener("click", ()=>{ flat.forEach(f=>{ f.syl.rest = false; f.syl.midi = sketch.key.root_midi + 7; }); render(); });
document.getElementById("exportBtn").addEventListener("click", ()=>{
 sketch.tempo_bpm = parseInt(document.getElementById("tempo").value) || 100; syncJson();
 const blob = new Blob([JSON.stringify(sketch,null,2)], {type:"application/json"});
 const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "sketch.json"; a.click(); URL.revokeObjectURL(a.href); });
function importSketch(obj){
 if (!obj || !Array.isArray(obj.sections)) throw new Error("sections 배열이 없는 JSON입니다");
 obj.sections.forEach(sec=>{ sec.energy = Math.max(0, Math.min(1, Number(sec.energy ?? 0.5)));
   sec.lines.forEach(line=>line.syllables.forEach(s=>{ s.midi = Math.max(0, Math.min(127, Math.round(Number(s.midi ?? 60)))); s.rest = !!s.rest; s.duration_beats = Number(s.duration_beats) > 0 ? Number(s.duration_beats) : 1; s.stress = Number(s.stress ?? 0.5); })); });
 sketch = obj; render(); }
document.getElementById("importFile").addEventListener("change", async e=>{
 const file = e.target.files[0]; if (!file) return;
 try{ importSketch(JSON.parse(await file.text())); }catch(err){ alert("JSON 가져오기 실패: " + err.message); } });
document.getElementById("applyJsonBtn").addEventListener("click", ()=>{
 try{ importSketch(JSON.parse(document.getElementById("jsonBox").value)); }catch(err){ alert("JSON 적용 실패: " + err.message); } });
document.getElementById("copyJsonBtn").addEventListener("click", ()=> navigator.clipboard.writeText(document.getElementById("jsonBox").value));
render();
</script>
</body>
</html>
"""


# --- CLI ---
def _read_text_arg(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    p = Path(path)
    if not p.exists():
        raise SketchError(f"파일을 찾을 수 없습니다: {p}")
    return p.read_text(encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="가사-멜로디 윤곽 스케치보드")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_an = sub.add_parser("analyze", help="가사 프로소디 분석")
    p_an.add_argument("lyrics")
    p_an.add_argument("--json", action="store_true")
    p_an.add_argument("-o", "--output", default=None)

    p_ed = sub.add_parser("editor", help="멜로디 윤곽 HTML 에디터 생성")
    p_ed.add_argument("lyrics")
    p_ed.add_argument("-o", "--output", default="sketch.html")
    p_ed.add_argument("--json-out", default=None, help="기본 윤곽 JSON도 함께 저장")
    p_ed.add_argument("--title", default=None)
    p_ed.add_argument("--tempo", type=int, default=100)
    p_ed.add_argument("--root-midi", type=int, default=60)
    p_ed.add_argument("--scale", default="major", choices=sorted(SCALES))

    p_ex = sub.add_parser("export", help="윤곽 JSON -> MIDI + Suno 태그 제안")
    p_ex.add_argument("sketch")
    p_ex.add_argument("--midi", default=None)
    p_ex.add_argument("--tags", action="store_true")
    p_ex.add_argument("--tags-out", default=None)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "analyze":
            analysis = analyze_lyrics(_read_text_arg(args.lyrics))
            out = json.dumps(analysis, ensure_ascii=False, indent=2) if args.json else render_analysis_text(analysis)
            print(out)
            if args.output:
                Path(args.output).write_text(out + "\n", encoding="utf-8")
                print(f"\n저장: {args.output}")
            return 0
        if args.cmd == "editor":
            lyrics = _read_text_arg(args.lyrics)
            title = args.title or (Path(args.lyrics).stem if args.lyrics != "-" else "untitled")
            sketch = build_sketch(analyze_lyrics(lyrics), title=title, tempo_bpm=args.tempo,
                                  root_midi=args.root_midi, scale_name=args.scale)
            Path(args.output).write_text(build_editor_html(sketch), encoding="utf-8")
            print(f"에디터 생성: {args.output} ({len(flatten_notes(sketch))}음절, 구간 {len(sketch['sections'])}개)")
            if args.json_out:
                Path(args.json_out).write_text(sketch_to_json(sketch) + "\n", encoding="utf-8")
                print(f"윤곽 JSON 저장: {args.json_out}")
            return 0
        if args.cmd == "export":
            sketch = load_sketch_json(_read_text_arg(args.sketch))
            if sketch.get("_clamped_notes"):
                print(f"주의: 범위 밖 음높이 {sketch['_clamped_notes']}개를 0~127로 클램프했습니다.")
            if args.midi:
                info = write_midi(sketch, args.midi)
                summary = parse_midi_summary(args.midi)
                print(f"MIDI 생성: {info['path']} ({info['bytes']} bytes, 노트 {summary['notes']}개, "
                      f"트랙 {summary['tracks']}개, 템포 {summary['tempo_bpm']} BPM, 엔진 {info['engine']})")
            if args.tags or args.tags_out or not args.midi:
                sug = suggest_suno_tags(sketch)
                lines = ["Suno 스타일 태그 제안:", sug["style_string"], "", "구간 메타태그 제안:"]
                lines += sug["section_metatags"]
                lines += ["", "근거:"] + [f"- {r}" for r in sug["rationale"]]
                lines += ["", f"통계: {json.dumps(sug['stats'], ensure_ascii=False)}"]
                text = "\n".join(lines)
                print(text)
                if args.tags_out:
                    Path(args.tags_out).write_text(text + "\n", encoding="utf-8")
                    print(f"\n태그 저장: {args.tags_out}")
            return 0
    except SketchError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"오류: 파일 처리 실패 — {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
