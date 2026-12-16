#!/usr/bin/env python3
"""suno_optimizer.py — Suno 최적 사용 정형화 도구 (루루 원정대 카이·타오 팀).

입력(주제·장르·분위기·보컬·언어·길이·캐릭터·버전)을 받아 Suno 제출용
최적 스타일 프롬프트 + 가사 골격 + 효과 태그 + Exclude Styles를 생성하고(build),
기존 검수소(suno_checker.py)와 자체 린터로 검수하며(check),
토너먼트(prompt-tournament) 연동 변형을 만든다(variants).

설계 근거: RESEARCH.md (리오 조사, 2026-12-16) — 버전별 글자 수 제한,
태그 순서=가중치, 디스크립터 4~7개 sweet spot, v6 프로듀서 브리프,
Exclude Styles 분리, 한국어 "sung in Korean" 첫 태그, 실패 4대 패턴 방지.

연동 자산 (기본 경로는 스크립트 위치 기준 상대 경로):
  - ../suno_checker.py                  검수 게이트 (충돌·차단 목록·구조 태그 체계 계승)
  - ../theme-identity/bibles.json       캐릭터 사운드 바이블
  - ../prompt-tournament/tournament.py  변형 생성 엔진

사용 예:
  python3 suno_optimizer.py build input.json --out-dir samples/luan
  python3 suno_optimizer.py build --topic "별빛 항해" --character 루안 --version v6 --json
  python3 suno_optimizer.py check samples/luan/build.json
  python3 suno_optimizer.py variants input.json -n 12 --seed 42 -o variants.json
  python3 suno_optimizer.py tags --genre ballad --mood dreamy

종료 코드: 0=정상/검수 통과, 1=검수 실패(ERROR 있음), 2=입력 오류.
"""
import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MUSIC_DIR = HERE.parent
CHECKER_PATH = MUSIC_DIR / "suno_checker.py"
BIBLES_PATH = MUSIC_DIR / "theme-identity" / "bibles.json"
TOURNAMENT_PATH = MUSIC_DIR / "prompt-tournament" / "tournament.py"

MAX_LINE_LEN = 45  # 가사 골격 한 줄 상한 (checker 권장 60보다 보수적)

# ---------------------------------------------------------------- 버전 프로파일
# RESEARCH.md §1.1, §7.2: 글자 수 제한과 프롬프트 성격이 버전마다 다르다.
VERSION_PROFILES = {
    "v4": {"style_limit": 200, "lyrics_limit": 3000, "title_limit": 80,
           "style_kind": "descriptors", "max_descriptors": 7,
           "pipe_cues": False, "end_tag": False,
           "note": "단순 디스크립터, Style 200자 하드 리밋 (초과분 조용히 잘림)"},
    "v4.5": {"style_limit": 1000, "lyrics_limit": 5000, "title_limit": 100,
             "style_kind": "conversational", "max_descriptors": None,
             "pipe_cues": False, "end_tag": False,
             "note": "대화형 서술문 선호, 헤비 장르·긴 곡에 강함"},
    "v5": {"style_limit": 1000, "lyrics_limit": 5000, "title_limit": 100,
           "style_kind": "descriptors", "max_descriptors": 7,
           "pipe_cues": False, "end_tag": False,
           "note": "간결한 디스크립터 5~8개, 과잉 지시에 약함"},
    "v5.5": {"style_limit": 1000, "lyrics_limit": 5000, "title_limit": 100,
             "style_kind": "descriptors", "max_descriptors": 7,
             "pipe_cues": True, "end_tag": True,
             "note": "v5 문법 + 파이프 큐, 비영어 발음 최상"},
    "v6": {"style_limit": 1000, "lyrics_limit": 5000, "title_limit": 100,
           "style_kind": "brief", "max_descriptors": None,
           "pipe_cues": True, "end_tag": True,
           "note": "프로듀서 브리프 서술, 태그 나열·인라인 부정어 무효, Variety 0 권장"},
}
VERSION_ALIASES = {"4": "v4", "v4": "v4", "4.5": "v4.5", "v4.5": "v4.5",
                   "5": "v5", "v5": "v5", "5.5": "v5.5", "v5.5": "v5.5",
                   "6": "v6", "v6": "v6"}
DEFAULT_VERSION = "v5.5"
STYLE_SOFT_TARGET = 800  # 실전 유효 구간 200~800자 (RESEARCH §1.1)


class InputError(Exception):
    """사용자 입력 오류 — 종료 코드 2 (트레이스백 없음)."""


def _load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise InputError(f"연동 모듈을 불러올 수 없습니다: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CHECKER = _load_module("suno_checker", CHECKER_PATH)

# ---------------------------------------------------------------- 정규화 사전
GENRE_ALIASES = {
    "케이팝": "k-pop", "kpop": "k-pop", "k-pop": "k-pop",
    "제이팝": "j-pop", "jpop": "j-pop", "j-pop": "j-pop",
    "팝": "pop", "pop": "pop",
    "발라드": "ballad", "ballad": "ballad",
    "락": "rock", "록": "rock", "rock": "rock",
    "메탈": "metal", "metal": "metal",
    "애니 오프닝": "anime opening", "애니메이션 오프닝": "anime opening",
    "anime opening": "anime opening", "애니송": "anime opening",
    "오케스트라": "orchestral", "orchestral": "orchestral",
    "히어로 오케스트라": "heroic orchestral", "heroic orchestral": "heroic orchestral",
    "edm": "edm", "전자음악": "edm",
    "로파이": "lofi", "lofi": "lofi", "lo-fi": "lofi",
    "재즈": "jazz", "jazz": "jazz",
    "포크": "folk", "folk": "folk",
    "신스웨이브": "synthwave", "synthwave": "synthwave",
    "힙합": "hip-hop", "hip-hop": "hip-hop", "hiphop": "hip-hop",
    "알앤비": "r&b", "r&b": "r&b", "rnb": "r&b",
    "칩튠": "chiptune", "chiptune": "chiptune",
    "시네마틱": "cinematic", "cinematic": "cinematic",
    "앰비언트": "ambient", "ambient": "ambient",
    "댄스": "dance pop", "dance pop": "dance pop",
    "어쿠스틱": "acoustic pop", "acoustic pop": "acoustic pop",
    "트로트": "korean trot", "korean trot": "korean trot",
}
# 넓은 "pop"은 서브장르로 정제한다 (RESEARCH §6.2: 장르가 너무 넓으면 실패)
POP_REFINEMENT = {"dreamy": "dream pop", "nostalgic": "synthpop", "energetic": "dance pop",
                  "cute": "bubblegum pop", "romantic": "bedroom pop", "dark": "dark pop"}

MOOD_ALIASES = {
    "신나는": "upbeat", "신남": "upbeat", "upbeat": "upbeat",
    "몽환": "dreamy", "몽환적": "dreamy", "dreamy": "dreamy",
    "슬픈": "melancholic", "애절한": "melancholic", "melancholic": "melancholic",
    "희망찬": "hopeful", "희망": "hopeful", "hopeful": "hopeful",
    "에너지": "energetic", "활기찬": "energetic", "energetic": "energetic",
    "차분한": "calm", "잔잔한": "calm", "calm": "calm",
    "로맨틱": "romantic", "romantic": "romantic",
    "모험": "adventurous", "모험적": "adventurous", "adventurous": "adventurous",
    "향수": "nostalgic", "그리운": "nostalgic", "nostalgic": "nostalgic",
    "어두운": "dark", "다크": "dark", "dark": "dark",
    "웅장한": "epic", "epic": "epic",
    "따뜻한": "warm", "warm": "warm",
    "밝은": "bright", "bright": "bright",
    "귀여운": "cute", "cute": "cute",
    "강렬한": "intense", "intense": "intense",
}

VOCAL_ALIASES = {
    "여성": "female", "여성 보컬": "female", "여자 보컬": "female",
    "female": "female", "female vocal": "female", "woman": "female",
    "남성": "male", "남성 보컬": "male", "남자 보컬": "male",
    "male": "male", "male vocal": "male", "man": "male",
    "듀엣": "duet", "duet": "duet", "duet vocal": "duet",
    "합창": "choir", "콰이어": "choir", "choir": "choir",
    "그룹": "group", "그룹 보컬": "group", "group": "group", "group vocals": "group",
    "랩": "rap", "rap": "rap", "rap vocal": "rap", "래퍼": "rap",
    "연주곡": "instrumental", "instrumental": "instrumental",
    "무보컬": "instrumental", "보컬 없음": "instrumental", "no vocals": "instrumental",
}

LANGUAGE_ALIASES = {
    "한국어": "ko", "한국말": "ko", "ko": "ko", "korean": "ko", "kr": "ko",
    "영어": "en", "en": "en", "english": "en",
    "일본어": "ja", "ja": "ja", "japanese": "ja", "jp": "ja",
}
# RESEARCH §3.2: 비영어는 "sung in [language]"를 Style 첫 태그로 (언어 드리프트 방지 1순위)
LANGUAGE_TAGS = {"ko": "sung in Korean", "en": None, "ja": "sung in Japanese"}
LANGUAGE_NAMES = {"ko": "한국어", "en": "영어", "ja": "일본어"}

LENGTH_ALIASES = {
    "짧게": "short", "짧은": "short", "short": "short",
    "표준": "standard", "보통": "standard", "standard": "standard", "normal": "standard",
    "길게": "long", "긴": "long", "long": "long", "풀버전": "long",
}

RANGE_TO_GENDER = {
    "soprano": "female", "mezzo": "female", "alto": "female",
    "tenor": "male", "baritone": "male", "bass": "male",
}

# ---------------------------------------------------------------- 장르 테이블
# (BPM 범위, 기본 악기, 효과 태그, 기본 무드, 프로덕션 문구, 이웃 장르, Exclude 가드)
GENRE_TABLE = {
    "k-pop": ((120, 140), "bright synth", ["catchy hook", "dance beat", "layered harmonies"],
              "upbeat", "glossy maximalist production with punchy snare",
              ["j-pop", "dance pop", "pop"], ["muddy low end", "lo-fi haze"]),
    "j-pop": ((125, 150), "bright synth", ["catchy melody", "sparkling piano"],
              "upbeat", "bright polished mix with crisp transients",
              ["k-pop", "anime opening", "pop"], ["muddy low end"]),
    "pop": ((100, 125), "piano", ["catchy hook", "sing-along chorus"],
            "upbeat", "wide polished mix with plate reverb",
            ["k-pop", "dance pop", "acoustic pop"], ["muddy low end", "harsh cymbals"]),
    "dance pop": ((118, 132), "synth bass", ["dance beat", "catchy hook"],
                  "energetic", "punchy modern drums with deep sub-bass",
                  ["k-pop", "edm", "pop"], ["muddy low end"]),
    "ballad": ((60, 80), "piano", ["emotional piano", "strings swell"],
               "melancholic", "spacious hall reverb with warm strings",
               ["orchestral ballad", "folk ballad", "acoustic pop"], ["EDM drops", "trap hi-hats"]),
    "rock": ((120, 145), "electric guitar", ["electric guitar riff", "driving drums"],
             "energetic", "raw live feel with tight dry drums",
             ["metal", "cinematic", "pop"], ["screamed vocals", "double-kick drums"]),
    "metal": ((140, 170), "distorted guitar", ["heavy riffs", "double-kick drums"],
              "intense", "heavy compressed mix with aggressive drums",
              ["rock", "cinematic"], ["soft ballad piano", "lo-fi haze"]),
    "anime opening": ((145, 170), "bright synth", ["uplifting melody", "soaring strings"],
                      "adventurous", "bright polished mix with crisp transients",
                      ["j-pop", "k-pop", "rock"], ["lo-fi haze", "muddy low end"]),
    "orchestral": ((95, 125), "strings", ["orchestral strings", "cinematic build"],
                   "epic", "spacious hall reverb with wide stereo image",
                   ["cinematic", "heroic orchestral", "orchestral pop"], ["trap hi-hats", "EDM drops"]),
    "heroic orchestral": ((112, 140), "brass & choir", ["epic brass", "choir harmonies"],
                          "epic", "grand hall reverb with powerful brass",
                          ["orchestral", "cinematic", "anime opening"], ["trap hi-hats", "EDM drops"]),
    "cinematic": ((90, 120), "strings & piano", ["cinematic strings", "emotional build"],
                  "epic", "spacious reverb with dynamic quiet-to-heavy transitions",
                  ["orchestral", "heroic orchestral", "ballad"], ["trap hi-hats"]),
    "edm": ((124, 140), "synth", ["synth drop", "four-on-the-floor beat"],
            "energetic", "deep sub-bass with sidechain compression",
            ["dance pop", "synthwave", "k-pop"], ["acoustic guitar", "lo-fi haze"]),
    "synthwave": ((110, 130), "retro synth", ["retro arpeggio", "neon atmosphere"],
                  "nostalgic", "warm analog saturation with tape delay",
                  ["edm", "chiptune", "pop"], ["trap hi-hats", "acoustic guitar"]),
    "chiptune": ((128, 150), "square-wave arpeggio synth", ["8-bit arpeggio", "playful energy"],
                 "upbeat", "crisp chiptune mix with punchy drums",
                 ["synthwave", "j-pop"], ["muddy low end"]),
    "lofi": ((70, 90), "lo-fi drums", ["warm piano chords", "vinyl texture"],
             "calm", "warm analog saturation with vinyl crackle",
             ["jazz", "ambient", "folk"], ["bright pop sheen", "EDM drops"]),
    "jazz": ((90, 120), "piano trio", ["walking bass", "brush drums"],
             "calm", "warm room sound with natural reverb",
             ["lofi", "r&b", "folk"], ["EDM drops", "autotune"]),
    "folk": ((90, 115), "acoustic guitar", ["fingerstyle guitar", "gentle harmonies"],
             "warm", "intimate room sound with natural dynamics",
             ["acoustic pop", "ballad"], ["synths", "electronic drums"]),
    "acoustic pop": ((92, 115), "acoustic guitar & piano", ["gentle strumming", "warm harmonies"],
                     "warm", "minimalist arrangement with natural room reverb",
                     ["folk", "pop", "ballad"], ["synths", "electronic drums"]),
    "hip-hop": ((85, 100), "boom bap beat", ["rhythmic rap verses", "deep bass"],
                "intense", "punchy snare with deep sub-bass",
                ["r&b", "edm"], ["pop sheen", "acoustic guitar"]),
    "r&b": ((80, 100), "smooth keys", ["smooth groove", "soulful harmonies"],
            "romantic", "silky mix with spacious plate reverb",
            ["jazz", "pop", "hip-hop"], ["harsh cymbals"]),
    "ambient": ((60, 80), "ambient pads", ["spacious pads", "gentle textures"],
                "calm", "vast spacious reverb with slow evolving textures",
                ["lofi", "cinematic"], ["heavy drums", "EDM drops"]),
    "korean trot": ((95, 110), "accordion", ["emotional vibrato", "nostalgic melody"],
                    "nostalgic", "warm vintage mix with bright accordion",
                    ["folk", "ballad"], ["trap hi-hats", "EDM drops"]),
}

GENRE_KEYWORDS = [
    ("heroic orchestral", "heroic orchestral"), ("anime", "anime opening"),
    ("trot", "korean trot"), ("chiptune", "chiptune"), ("synthwave", "synthwave"),
    ("electronic", "synthwave"), ("ballad", "ballad"), ("metal", "metal"),
    ("rock", "rock"), ("hip-hop", "hip-hop"), ("hip hop", "hip-hop"),
    ("r&b", "r&b"), ("jazz", "jazz"), ("lofi", "lofi"), ("lo-fi", "lofi"),
    ("ambient", "ambient"), ("cinematic", "cinematic"), ("orchestral", "orchestral"),
    ("march", "folk"), ("folk", "folk"), ("acoustic", "acoustic pop"),
    ("storybook", "folk"), ("synth pop", "pop"), ("k-pop", "k-pop"),
    ("j-pop", "j-pop"), ("dance", "dance pop"), ("edm", "edm"), ("pop", "pop"),
]

# ---------------------------------------------------------------- 효과 태그 사전
EFFECT_TAGS_BY_GENRE = {g: list(v[2]) for g, v in GENRE_TABLE.items()}
EFFECT_TAGS_BY_MOOD = {
    "upbeat": ["bright energy", "feel-good groove"],
    "dreamy": ["dreamy atmosphere", "soft glow"],
    "melancholic": ["emotional depth", "bittersweet tone"],
    "hopeful": ["uplifting lift", "warm glow"],
    "energetic": ["driving rhythm", "bold energy"],
    "calm": ["gentle flow", "peaceful mood"],
    "romantic": ["tender emotion", "sweet harmonies"],
    "adventurous": ["adventure spirit", "soaring melody"],
    "nostalgic": ["nostalgic warmth", "retro glow"],
    "dark": ["dark atmosphere", "tense mood"],
    "epic": ["grand scale", "soaring climax"],
    "warm": ["warm embrace", "cozy feeling"],
    "bright": ["sparkling tone", "sunny melody"],
    "cute": ["playful charm", "bouncy rhythm"],
    "intense": ["powerful impact", "bold energy"],
}
# 프로덕션 문구는 "소리 묘사"만 (RESEARCH §5: 품질 판정어는 무효)
PRODUCTION_PHRASES = [
    "wide polished mix with plate reverb", "punchy snare with tight dry kick",
    "warm analog saturation with tape delay", "deep sub-bass with sidechain compression",
    "spacious hall reverb with wide stereo image", "crisp transients with bright top end",
    "close-miked vocal above the band", "raw live feel with natural dynamics",
    "minimalist arrangement with room reverb", "vinyl crackle with warm saturation",
    "glossy maximalist production with punchy snare",
    "dynamic quiet-to-heavy transitions",
]
# 품질 판정어·추상 형용사 -> 소리 디스크립터 제안 (RESEARCH §5.1, §6.1 실패 4)
BANNED_QUALITY_WORDS = ["professional", "mastered", "high quality", "studio quality",
                        "best quality", "lufs", "perfect quality", "top quality"]
ABSTRACT_WORDS = {
    "beautiful": "warm piano with soft strings", "amazing": "punchy snare with bright synth lead",
    "awesome": "driving drums with bold synth", "incredible": "soaring strings with powerful brass",
    "wonderful": "warm harmonies with gentle piano", "magical": "celesta sparkle with shimmering pads",
    "perfect": "wide polished mix with crisp transients", "stunning": "grand hall reverb with soaring melody",
    "epic": "brass and choir with grand hall reverb",
}
VOCAL_DELIVERY = {
    "energetic": "with soaring chorus delivery", "upbeat": "with bright soaring delivery",
    "adventurous": "with soaring chorus delivery", "epic": "with powerful belt delivery",
    "intense": "with powerful belt delivery", "melancholic": "with intimate close-mic delivery",
    "dreamy": "with soft breathy delivery", "calm": "with gentle close-mic delivery",
    "romantic": "with tender delivery", "warm": "with warm tender delivery",
    "nostalgic": "with wistful delivery", "hopeful": "with uplifting delivery",
    "bright": "with bright clear delivery", "cute": "with playful sweet delivery",
    "dark": "with haunting delivery",
}
MOOD_TIMBRE = {
    "dreamy": "dreamy breathy", "melancholic": "warm emotive", "calm": "soft gentle",
    "epic": "powerful", "intense": "powerful", "energetic": "bright powerful",
    "upbeat": "bright clear", "cute": "sweet bright", "dark": "dark haunting",
    "romantic": "sweet warm", "warm": "warm", "bright": "bright clear",
    "hopeful": "bright warm", "adventurous": "bright powerful", "nostalgic": "warm wistful",
}
MOOD_BPM_SHIFT = {
    "energetic": 10, "upbeat": 6, "adventurous": 6, "epic": 4, "intense": 8,
    "cute": 4, "bright": 4, "hopeful": 2, "romantic": -4, "dreamy": -4,
    "nostalgic": -2, "melancholic": -6, "calm": -8, "dark": 0, "warm": -2,
}
MOOD_NEIGHBORS = {
    "upbeat": ["energetic", "hopeful", "bright", "adventurous"],
    "energetic": ["upbeat", "intense", "adventurous"],
    "dreamy": ["calm", "romantic", "nostalgic"],
    "melancholic": ["nostalgic", "dreamy", "calm"],
    "hopeful": ["upbeat", "warm", "bright"],
    "calm": ["dreamy", "warm", "nostalgic"],
    "romantic": ["warm", "dreamy", "hopeful"],
    "adventurous": ["epic", "upbeat", "hopeful"],
    "nostalgic": ["warm", "dreamy", "melancholic"],
    "dark": ["intense", "melancholic", "epic"],
    "epic": ["adventurous", "intense", "hopeful"],
    "warm": ["hopeful", "romantic", "calm"],
    "bright": ["upbeat", "cute", "hopeful"],
    "cute": ["bright", "upbeat", "warm"],
    "intense": ["energetic", "dark", "epic"],
}
# checker 규칙 밖의 추가 모순 쌍 (RESEARCH §6.1 실패 1: calm+aggressive, lo-fi+heavy metal)
EXTENDED_CONTRADICTIONS = [
    ({"calm", "gentle", "peaceful", "soft"}, {"aggressive", "intense", "heavy", "brutal"},
     "차분한 무드와 공격적/헤비 지정이 모순"),
    ({"lofi", "lo-fi"}, {"metal", "heavy metal", "brutal"}, "로파이 질감과 헤비메탈이 모순"),
    ({"dreamy", "dream"}, {"aggressive", "brutal"}, "몽환 무드와 공격적 지정이 모순"),
    ({"acoustic"}, {"edm", "synthwave", "electronic dance"}, "어쿠스틱과 강한 전자음악이 모순"),
]

STRUCTURE_STANDARD = ["[Intro]", "[Verse 1]", "[Pre-Chorus]", "[Chorus]",
                      "[Verse 2]", "[Bridge]", "[Final Chorus]", "[Outro]"]
STRUCTURE_SHORT = ["[Intro]", "[Verse 1]", "[Chorus]", "[Bridge]", "[Final Chorus]", "[Outro]"]
STRUCTURE_LONG = ["[Intro]", "[Verse 1]", "[Pre-Chorus]", "[Chorus]",
                  "[Verse 2]", "[Chorus]", "[Bridge]", "[Final Chorus]", "[Outro]"]
STRUCTURE_KPOP = ["[Intro]", "[Verse 1]", "[Pre-Chorus]", "[Chorus]", "[Post-Chorus]",
                  "[Verse 2]", "[Pre-Chorus]", "[Chorus]", "[Bridge]", "[Final Chorus]", "[Outro]"]
STRUCTURE_KPOP_SWITCHUP = ["[Intro]", "[Verse 1]", "[Pre-Chorus]", "[Chorus]", "[Post-Chorus]",
                           "[Verse 2]", "[Pre-Chorus]", "[Chorus]", "[Verse 3]", "[Instrumental]",
                           "[Bridge]", "[Final Chorus]", "[Outro]"]
STRUCTURES = {"short": STRUCTURE_SHORT, "standard": STRUCTURE_STANDARD, "long": STRUCTURE_LONG}

# 파이프 큐 (v5.5~v6, RESEARCH §2.2/§2.6): 섹션 헤더에 수행 지시를 붙인다
PIPE_CUES = {
    "[Intro]": "soft entry, main instrument first",
    "[Verse 1]": "close and conversational",
    "[Verse 2]": "close and conversational",
    "[Verse 3]": "rap verse, rhythmic flow",
    "[Pre-Chorus]": "rising, building into the hook",
    "[Chorus]": "full voice, hook up front",
    "[Post-Chorus]": "chant hook with backing vocals",
    "[Bridge]": "stripped back, emotional shift",
    "[Final Chorus]": "full voice, biggest lift",
    "[Instrumental]": "dance break, heavy beat",
    "[Outro]": "short instrumental outro",
}
END_TAG = "[End | clean ending]"

LYRIC_METATAGS = ["[Intro]", "[Verse 1]", "[Verse 2]", "[Verse 3]", "[Pre-Chorus]", "[Chorus]",
                  "[Post-Chorus]", "[Bridge]", "[Final Chorus]", "[Outro]", "[Instrumental]",
                  "[Guitar Solo]", "[Piano Solo]", "[End | clean ending]"]


# ---------------------------------------------------------------- 공통 유틸
def load_json_file(path, what="입력 파일"):
    p = Path(path)
    if not p.exists():
        raise InputError(f"{what}을(를) 찾을 수 없습니다: {p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise InputError(f"{what} JSON 파싱 실패: {p} ({e})")
    except OSError as e:
        raise InputError(f"{what}을(를) 읽을 수 없습니다: {p} ({e})")


def write_json_file(path, payload):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_bibles(path=None):
    p = Path(path) if path else BIBLES_PATH
    if not p.exists():
        raise InputError(f"바이블 파일을 찾을 수 없습니다: {p}")
    data = load_json_file(p, "바이블 파일")
    if not isinstance(data, dict) or not isinstance(data.get("bibles"), dict):
        raise InputError(f"바이블 파일 형식이 올바르지 않습니다 (bibles 객체 필요): {p}")
    return data["bibles"]


def genre_table_key(genre):
    g = genre.lower()
    if g in GENRE_TABLE:
        return g
    for kw, key in GENRE_KEYWORDS:
        if kw in g:
            return key
    return "pop"


def normalize_version(value):
    if value is None:
        return DEFAULT_VERSION
    if not isinstance(value, str):
        raise InputError(f"'version'은 문자열이어야 합니다: {value!r}")
    v = VERSION_ALIASES.get(value.strip().lower())
    if v is None:
        raise InputError(f"알 수 없는 버전: '{value}' (허용: {', '.join(VERSION_PROFILES)})")
    return v


def split_descriptors(style):
    """스타일 프롬프트를 디스크립터(콤마 청크) 목록으로 나눈다."""
    return [t.strip() for t in re.split(r"[,;]", style or "") if t.strip()]


def count_syllables(line, language):
    """줄 음절 수 근사 (RESEARCH §2.5: 한 줄 6~12음절 최적)."""
    if language == "ko":
        return sum(1 for ch in line if "가" <= ch <= "힣")
    if language == "ja":
        return sum(1 for ch in line if ("ぁ" <= ch <= "ヶ") or ("一" <= ch <= "鿿"))
    words = re.findall(r"[A-Za-z']+", line)
    total = 0
    for w in words:
        total += max(1, len(re.findall(r"[aeiouy]+", w.lower())))
    return total


# ---------------------------------------------------------------- 아티스트 차단 정화
def _artist_patterns(name):
    if name.isascii():
        return re.compile(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", re.IGNORECASE)
    return re.compile(re.escape(name))


def sanitize_text(text, warnings, field):
    """실존 아티스트명과 'in the style of' 패턴을 제거한다 (suno_checker 차단 목록 계승)."""
    if not text:
        return text
    out = text
    m = re.search(r"(in the style of|style of|like)\s+([A-Z][A-Za-z ]{2,30})", out)
    if m:
        warnings.append(f"{field}: 아티스트 모방 패턴 '{m.group(0).strip()}' 제거 "
                        f"(sub-genre+era+region 디스크립터로 분해하세요)")
        out = out.replace(m.group(0), "").strip(" ,")
    for name in CHECKER.ARTIST_BLOCKLIST:
        pat = _artist_patterns(name)
        if pat.search(out):
            warnings.append(f"{field}: 실존 아티스트 이름 '{name}' 제거 (Suno 필터링 정책)")
            out = pat.sub("", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,")
    return out


def sanitize_tag(tag, warnings, field, exclude_sink):
    """태그 하나를 정화한다. 품질 판정어는 소리 묘사로 교체, 부정 태그는 Exclude로 이동."""
    t = sanitize_text(tag.strip(), warnings, field)
    if not t:
        return None
    low = t.lower()
    # 부정 태그: Style 안 "no drums"는 v6에서 역효과 -> Exclude로 이동 (RESEARCH §3.3)
    m = re.match(r"^(no|without|not)\s+(.+)$", low)
    if m:
        term = m.group(2).strip()
        exclude_sink.append(term)
        warnings.append(f"{field}: 부정 태그 '{t}'를 Style에서 Exclude Styles로 이동 ('{term}')")
        return None
    if "없음" in t or "무보컬" in t:
        warnings.append(f"{field}: 부정 태그 '{t}' 제거 (부정은 Exclude Styles에 평문으로)")
        return None
    for banned in BANNED_QUALITY_WORDS:
        if banned in low:
            replacement = ABSTRACT_WORDS.get("perfect", "wide polished mix with crisp transients")
            warnings.append(f"{field}: 품질 판정어 '{banned}'는 무효 — 소리 묘사 '{replacement}'로 교체")
            t = re.sub(re.escape(banned), "", t, flags=re.IGNORECASE).strip(" ,")
            if not t:
                return replacement
            low = t.lower()
    for abstract, suggestion in ABSTRACT_WORDS.items():
        if re.search(rf"(?<![A-Za-z]){abstract}(?![A-Za-z])", low) and abstract != "epic":
            warnings.append(f"{field}: 추상 형용사 '{abstract}' — 소리 디스크립터 '{suggestion}' 권장")
    return t


# ---------------------------------------------------------------- 충돌 해소
def _conflict_hits(tags):
    """suno_checker STYLE_CONFLICTS + 확장 모순 쌍으로 충돌을 찾는다."""
    low = [t.lower() for t in tags]

    def hit(patterns, pool=None):
        found = []
        for pat in patterns:
            rx = re.compile(rf"(?<![A-Za-z가-힣]){re.escape(pat)}(?![A-Za-z가-힣])", re.IGNORECASE)
            if any(rx.search(t) for t in (low if pool is None else pool)):
                found.append(pat)
        return found

    negation_rx = re.compile(r"(no\s+vocals?|no\s+singing|without\s+vocals|보컬\s*없음|무보컬)")
    vocal_side = [t for t in low if not negation_rx.search(t)]
    out = []
    for set_a, set_b, msg in list(CHECKER.STYLE_CONFLICTS) + EXTENDED_CONTRADICTIONS:
        ha = hit(set_a)
        hb = hit(set_b, vocal_side) if "instrumental" in set_a else hit(set_b)
        if ha and hb:
            out.append((ha, hb, msg))
    return out


def _tags_matching(tags, patterns):
    rx_list = [re.compile(rf"(?<![A-Za-z가-힣]){re.escape(p)}(?![A-Za-z가-힣])", re.IGNORECASE)
               for p in patterns]
    return [t for t in tags if any(rx.search(t) for rx in rx_list)]


def resolve_conflicts(slots, warnings):
    """slots: [(slot, tag)] 조립 순서 순. 충돌 시 낮은 우선순위 태그부터 제거.

    보호 슬롯(language/genre/vocal)은 제거하지 않는다 (실패 패턴 1: 모순 쌓기 방지).
    """
    protected = {"language", "genre", "vocal"}
    slots = list(slots)
    for _ in range(24):
        tags = [t for _s, t in slots]
        hits = _conflict_hits(tags)
        if not hits:
            break
        ha, hb, msg = hits[0]
        involved = _tags_matching(tags, ha + hb)
        removable = [(i, s, t) for i, (s, t) in enumerate(slots)
                     if t in involved and s not in protected]
        if not removable:
            warnings.append(f"태그 충돌 해소 불가 (보호 슬롯 충돌): {msg} — 수동 조정 필요")
            break
        idx, _slot, tag = removable[-1]
        warnings.append(f"모순 해소: '{tag}' 제거 ({msg})")
        slots.pop(idx)
    return slots


def dedup_slots(slots, warnings):
    def key(t):
        return re.sub(r"[^0-9a-z가-힣]", "", t.lower())
    seen, out = {}, []
    for slot, tag in slots:
        k = key(tag)
        if k in seen:
            warnings.append(f"중복 태그 제거: '{tag}' ('{seen[k]}'와 동일)")
            continue
        seen[k] = tag
        out.append((slot, tag))
    return out


def trim_slots(slots, profile, warnings):
    """디스크립터 수(4~7 sweet spot)와 버전별 글자 수 제한에 맞게 줄인다.

    BPM은 바이블로 잠긴 템포라 보호한다. 치환 태그 때문에 BPM이 밀려나면
    곡의 속도 정체성이 사라지므로, 과부하 시에는 mood/production 쪽을 먼저 줄인다.
    """
    protected = {"language", "genre", "vocal", "bpm"}
    slots = list(slots)
    max_desc = profile.get("max_descriptors")
    if max_desc:
        while len(slots) > max_desc:
            removable = [i for i, (s, _t) in enumerate(slots) if s not in protected]
            if not removable:
                break
            i = removable[-1]
            warnings.append(f"디스크립터 과부하 방지 (sweet spot {max_desc}개): '{slots[i][1]}' 제외")
            slots.pop(i)
    limit = profile["style_limit"]
    while len(", ".join(t for _s, t in slots)) > limit:
        removable = [i for i, (s, _t) in enumerate(slots) if s not in protected]
        if not removable:
            warnings.append(f"스타일 프롬프트가 버전 제한 {limit}자를 초과하나 보호 태그만 남아 유지")
            break
        i = removable[-1]
        warnings.append(f"스타일 길이 제한 ({limit}자, 초과분은 조용히 잘림): '{slots[i][1]}' 제외")
        slots.pop(i)
    return slots


# ---------------------------------------------------------------- 입력 파싱
INPUT_FIELDS = {"topic", "theme", "title", "genre", "mood", "vocal", "language",
                "length", "character", "bpm", "version", "extra_tags", "avoid",
                "pronunciation_fixes", "code_switching", "kpop_switchup", "hook"}


def _req_str(data, field):
    v = data.get(field)
    if v is not None and not isinstance(v, str):
        raise InputError(f"'{field}'은(는) 문자열이어야 합니다: {v!r}")
    return v.strip() if isinstance(v, str) else None


def parse_input(data):
    """입력 JSON을 검증·정규화한다. 깨진 입력은 InputError (종료 코드 2)."""
    if not isinstance(data, dict):
        raise InputError("입력은 JSON 객체여야 합니다.")
    unknown = [k for k in data if k not in INPUT_FIELDS]
    if unknown:
        raise InputError(f"알 수 없는 입력 항목: {unknown} (허용: {sorted(INPUT_FIELDS)})")

    topic = _req_str(data, "topic") or _req_str(data, "theme")
    title = _req_str(data, "title")
    character = _req_str(data, "character")
    if not topic and not character:
        raise InputError("'topic'(주제) 또는 'character'(캐릭터명) 중 하나는 필요합니다.")

    genre_raw = _req_str(data, "genre")
    genre = None
    if genre_raw:
        genre = GENRE_ALIASES.get(genre_raw.lower(), genre_raw.lower())

    mood_raw = _req_str(data, "mood")
    mood = None
    if mood_raw:
        mood = MOOD_ALIASES.get(mood_raw.lower(), mood_raw.lower())
        if mood not in EFFECT_TAGS_BY_MOOD and mood not in MOOD_BPM_SHIFT:
            raise InputError(f"알 수 없는 분위기: '{mood_raw}' (허용 예: {', '.join(sorted(MOOD_ALIASES)[:8])} …)")

    vocal_raw = _req_str(data, "vocal")
    vocal = None
    if vocal_raw:
        vocal = VOCAL_ALIASES.get(vocal_raw.lower())
        if vocal is None:
            raise InputError(f"알 수 없는 보컬 지정: '{vocal_raw}' "
                             f"(허용: female/male/duet/choir/group/rap/instrumental 또는 한국어 표기)")

    lang_raw = _req_str(data, "language")
    language = "ko"
    if lang_raw:
        language = LANGUAGE_ALIASES.get(lang_raw.lower())
        if language is None:
            raise InputError(f"알 수 없는 언어: '{lang_raw}' (허용: ko/en/ja 또는 한국어/영어/일본어)")

    len_raw = _req_str(data, "length")
    length = "standard"
    if len_raw:
        length = LENGTH_ALIASES.get(len_raw.lower())
        if length is None:
            raise InputError(f"알 수 없는 길이: '{len_raw}' (허용: short/standard/long)")

    bpm = data.get("bpm")
    if bpm is not None:
        if not isinstance(bpm, int) or isinstance(bpm, bool) or not (40 <= bpm <= 220):
            raise InputError(f"'bpm'은 40~220 범위의 정수여야 합니다: {bpm!r}")

    extra_tags = data.get("extra_tags") or []
    if not isinstance(extra_tags, list) or not all(isinstance(x, str) for x in extra_tags):
        raise InputError("'extra_tags'는 문자열 목록이어야 합니다.")
    avoid = data.get("avoid") or []
    if not isinstance(avoid, list) or not all(isinstance(x, str) for x in avoid):
        raise InputError("'avoid'는 문자열 목록이어야 합니다.")

    fixes = data.get("pronunciation_fixes") or {}
    if not isinstance(fixes, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in fixes.items()):
        raise InputError("'pronunciation_fixes'는 {단어: 교정표기} 객체여야 합니다.")

    for flag in ("code_switching", "kpop_switchup"):
        if flag in data and not isinstance(data[flag], bool):
            raise InputError(f"'{flag}'은(는) true/false여야 합니다: {data[flag]!r}")

    return {
        "topic": topic, "title": title, "character": character,
        "genre": genre, "mood": mood, "vocal": vocal, "language": language,
        "length": length, "bpm": bpm, "version": normalize_version(data.get("version")),
        "extra_tags": extra_tags, "avoid": avoid, "pronunciation_fixes": fixes,
        "code_switching": bool(data.get("code_switching", False)),
        "kpop_switchup": bool(data.get("kpop_switchup", False)),
        "hook": _req_str(data, "hook"),
    }


def get_bible(bibles, character):
    bible = bibles.get(character)
    if bible is None:
        names = sorted(bibles)
        sample = ", ".join(names[:8])
        raise InputError(f"'{character}' 바이블이 없습니다 (등록 {len(names)}명: {sample} …). "
                         f"theme-identity에서 등록하거나 캐릭터명을 확인하세요.")
    return bible


# ---------------------------------------------------------------- 가사 템플릿
# 한 줄 6~12음절 (RESEARCH §2.5). {topic}/{hook}/{name} 자리표시자는 길이 맞춤 후 치환.
LYRIC_TEMPLATES = {
    "ko": {
        "intro": ["{topic} 향해 빛이 번져와"],
        "verse1": ["작은 발걸음 모험이 시작돼", "{topic} 향해 문이 열리고 있어",
                   "손을 잡고 함께 걸어가자", "두려움은 바람에 날려버려"],
        "pre": ["심장이 쿵쿵 뛰는 이 순간", "우리의 이야기가 빛나기 시작해"],
        "chorus": ["{hook} 함께 가자", "끝없는 하늘 저 너머로",
                   "반짝이는 꿈을 향해 달려", "우리의 노래가 울려 퍼져"],
        "chorus_en": ["Shine on, we run to the light", "끝없는 하늘 저 너머로",
                      "반짝이는 꿈을 향해 달려", "우리의 노래가 울려 퍼져"],
        "post": ["{hook} 함께 가자", "(함께 가자, 함께 가자)"],
        "verse2": ["힘든 날도 함께 이겨낼 거야", "웃음소리 가득한 이 길 위에서",
                   "포기하지 않는 마음 하나로", "내일을 향해 한 걸음 더"],
        "rap": ["별빛 아래 리듬을 타", "빠르게 달려 멈추지 마",
                "우리 이름 하늘에 새겨", "이 순간을 놓치지 마"],
        "bridge": ["잠시 멈춰 하늘을 올려봐", "우리가 만든 별자리 보여"],
        "outro": ["{hook} 함께 가자", "영원히 빛나는 우리의 노래"],
    },
    "en": {
        "intro": ["Starlight falls on the road ahead"],
        "verse1": ["Small steps begin the journey now", "{topic} calls beyond the gate",
                   "Take my hand and walk with me", "Let the wind carry our fear"],
        "pre": ["My heart is beating loud and fast", "Our story starts to shine at last"],
        "chorus": ["{hook}, we fly together", "To the sky beyond the blue",
                   "Running toward the shining dream", "Our song will echo through"],
        "chorus_en": ["{hook}, we fly together", "To the sky beyond the blue",
                      "Running toward the shining dream", "Our song will echo through"],
        "post": ["{hook}, we fly together", "(oohs and aahs)"],
        "verse2": ["Hard days will pass, we stand as one", "Laughter fills the road we run",
                   "With a heart that never yields", "One more step toward tomorrow"],
        "rap": ["Ride the rhythm under stars", "Move so fast, forget the scars",
                "Write our names across the sky", "Hold this moment, never let it fly"],
        "bridge": ["Stop a while and look above", "See the stars we made with love"],
        "outro": ["{hook}, we fly together", "Our song will shine forever"],
    },
    "ja": {
        "intro": ["星あかりが道を照らす"],
        "verse1": ["小さな一歩で冒険が始まる", "{topic}へ扉が開く",
                   "手を取って共に歩こう", "恐れは風に飛ばして"],
        "pre": ["心臓が高鳴るこの瞬間", "物語が光り始める"],
        "chorus": ["{hook}共に行こう", "終わらない空の彼方へ",
                   "輝く夢へ走り出そう", "僕らの歌が響き渡る"],
        "chorus_en": ["Shine on, we run to the light", "終わらない空の彼方へ",
                      "輝く夢へ走り出そう", "僕らの歌が響き渡る"],
        "post": ["{hook}共に行こう", "(共に行こう、共に行こう)"],
        "verse2": ["辛い日も共に乗り越える", "笑い声あふれるこの道で",
                   "諦めない心ひとつで", "明日へあと一歩進もう"],
        "rap": ["星空の下リズムに乗れ", "速く走って止まるな",
                "名前を空に刻み込め", "この瞬間を逃すな"],
        "bridge": ["少し止まって空を見上げて", "僕らが作った星座が見える"],
        "outro": ["{hook}共に行こう", "永遠に光る僕らの歌"],
    },
}
INSTRUMENTAL_CUES = {
    "ko": {"intro": ["*부드러운 도입부*"], "verse1": ["*주제 선율 등장*"],
           "pre": ["*긴장감 상승*"], "chorus": ["*주제 선율 전개*"],
           "post": ["*주제 선율 변주*"], "verse2": ["*선율 발전*"],
           "rap": ["*리듬 강조*"], "bridge": ["*조용한 전환*"], "outro": ["*잔잔한 마무리*"]},
    "en": {"intro": ["*soft intro*"], "verse1": ["*main theme enters*"],
           "pre": ["*tension rising*"], "chorus": ["*theme in full*"],
           "post": ["*theme variation*"], "verse2": ["*melody develops*"],
           "rap": ["*rhythm feature*"], "bridge": ["*quiet turn*"], "outro": ["*gentle ending*"]},
    "ja": {"intro": ["*静かな導入*"], "verse1": ["*主題旋律*"], "pre": ["*高まり*"],
           "chorus": ["*主題展開*"], "post": ["*主題変奏*"], "verse2": ["*旋律発展*"],
           "rap": ["*リズム強調*"], "bridge": ["*静かな転換*"], "outro": ["*穏やかな終わり*"]},
}
SECTION_KEYS = {"[Intro]": "intro", "[Verse 1]": "verse1", "[Verse 2]": "verse2",
                "[Verse 3]": "rap", "[Pre-Chorus]": "pre", "[Chorus]": "chorus",
                "[Post-Chorus]": "post", "[Bridge]": "bridge",
                "[Final Chorus]": "chorus", "[Outro]": "outro", "[Instrumental]": None}
FALLBACK_TOPIC = {"ko": "별빛 모험", "en": "starlight adventure", "ja": "星の冒険"}


def _shrink_phrase(phrase, probe_of, language):
    """구절을 줄여 한 줄 6~12음절·45자 안에 맞춘다. 단어 경계를 우선 존중한다."""
    t = phrase
    probe = probe_of(t)
    while t and (count_syllables(probe, language) > 12 or len(probe) > MAX_LINE_LEN):
        words = t.split()
        if len(words) > 1:
            t = " ".join(words[:-1])
        else:
            t = t[:-1].strip()
        probe = probe_of(t)
    return t


def _fit_line(template, topic, hook, name, language):
    line = template.replace("{name}", name or "")
    if "{topic}" in line:
        t = _shrink_phrase(topic, lambda x: line.replace("{topic}", x).replace("{hook}", hook), language)
        line = line.replace("{topic}", t or FALLBACK_TOPIC[language])
    if "{hook}" in line:
        h = _shrink_phrase(hook, lambda x: line.replace("{hook}", x), language)
        line = line.replace("{hook}", h or FALLBACK_TOPIC[language])
    return re.sub(r"\s{2,}", " ", line).strip()


def build_lyrics(ctx):
    """가사 골격 생성: 구조 태그는 자기 줄 + 앞뒤 빈 줄, 코러스는 전문 반복 (RESEARCH §2)."""
    language = ctx["language"]
    profile = ctx["profile"]
    instrumental = ctx["vocal"] == "instrumental"
    if ctx["genre_key"] == "k-pop" and ctx["length"] != "short":
        structure = STRUCTURE_KPOP_SWITCHUP if ctx["kpop_switchup"] else STRUCTURE_KPOP
    else:
        structure = STRUCTURES[ctx["length"]]
    templates = INSTRUMENTAL_CUES[language] if instrumental else LYRIC_TEMPLATES[language]
    topic = ctx["topic_short"]
    hook = ctx["hook"]
    name = ctx["character"] or ""

    sections = []
    for tag in structure:
        key = SECTION_KEYS.get(tag)
        header = tag
        if profile["pipe_cues"] and tag in PIPE_CUES:
            cue = PIPE_CUES[tag]
            if tag == "[Bridge]" and ctx["instrument"]:
                cue = f"stripped back, {ctx['instrument']} only"
            if tag == "[Intro]" and ctx["instrument"]:
                cue = f"{ctx['instrument']} intro, soft entry"
            header = f"{tag[:-1]} | {cue}]"
        lines = []
        if key is not None:
            body_key = key
            if key == "chorus" and ctx["code_switching"] and language != "en":
                body_key = "chorus_en"
            lines = [_fit_line(t, topic, hook, name, language) for t in templates[body_key]]
            # 백킹보컬 괄호 라인 (괄호는 "불러지는" 내용 — RESEARCH §2.1).
            # 후렴 본문은 전 구간 동일해야 하므로 모든 코러스에 같은 백킹 라인을 넣는다.
            if key == "chorus" and not instrumental:
                lines.append({"ko": "(함께 가자)", "en": "(oohs and aahs)",
                              "ja": "(共に行こう)"}[language])
        sections.append((header, lines))

    text = "\n\n".join(h + ("\n" + "\n".join(ls) if ls else "") for h, ls in sections)
    if profile["end_tag"]:
        text += f"\n\n{END_TAG}"
    # 발음 교정: 틀리는 단어만 음절 하이픈 표기로 (RESEARCH §3.2)
    for word, fix in ctx["pronunciation_fixes"].items():
        text = text.replace(word, fix)
    return text, structure


def normalize_lyrics_for_checker(lyrics):
    """파이프 큐·[End] 등 checker보다 새로운 문법을 checker가 이해하는 형태로 정규화한다.

    반환: (정규화된 가사, 정규화 내역 목록). 원본 골격은 그대로 제출용으로 유지된다.
    """
    notes = []
    out_lines = []
    for line in lyrics.splitlines():
        m = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if m:
            inner = m.group(1).strip()
            if "|" in inner:
                base = inner.split("|")[0].strip()
                notes.append(f"파이프 큐 '[{inner}]' -> '[{base}]'로 정규화해 검수")
                if base.lower() == "end":
                    notes.append("[End] 종료 태그는 검수에서 제외 ([Outro]로 마무리 확인)")
                    continue
                out_lines.append(f"[{base}]")
                continue
            if inner.lower() == "end":
                notes.append("[End] 종료 태그는 검수에서 제외")
                continue
        out_lines.append(line)
    return "\n".join(out_lines), notes


# ---------------------------------------------------------------- 빌드 핵심
def _stem_match(a, b):
    return a == b or (len(a) >= 6 and (b.startswith(a[:6]) or a.startswith(b[:6])))


def _stem_hit(term, text):
    """금지 요소와 텍스트의 어간 겹침 검사 (distortion vs distorted guitar 등).

    금지 요소 필터링용 보수적 검사: 토큰 하나라도 겹치면 겹친 것으로 본다.
    """
    term_tokens = set(re.findall(r"[a-z]+", term.lower()))
    text_tokens = set(re.findall(r"[a-z]+", text.lower()))
    return any(_stem_match(tt, xt) for tt in term_tokens for xt in text_tokens)


def _term_contradicts_style(term, style):
    """Exclude 용어가 Style과 모순인지 검사: 용어의 모든 토큰이 Style에 있어야 모순.

    'male vocals' vs 'female vocal'처럼 일부 토큰만 겹치는 성별 잠금은 모순이 아니다.
    """
    term_tokens = set(re.findall(r"[a-z]+", term.lower()))
    if not term_tokens:
        return False
    text_tokens = set(re.findall(r"[a-z]+", style.lower()))
    return all(any(_stem_match(tt, xt) for xt in text_tokens) for tt in term_tokens)


def prepare_context(inp, bibles, warnings):
    """입력과 바이블을 병합해 빌드 컨텍스트를 만든다."""
    character = inp["character"]
    bible = get_bible(bibles, character) if character else None

    topic = sanitize_text(inp["topic"] or "", warnings, "topic") if inp["topic"] else ""
    if not topic and character:
        topic = f"{character} 테마송"
    if not topic:
        topic = FALLBACK_TOPIC[inp["language"]]
        warnings.append("주제가 정화 과정에서 비어 기본 주제로 대체")

    genre = inp["genre"]
    if genre is None and bible:
        genre = bible["genre"]
    if genre is None:
        genre = "pop"
    genre_key = genre_table_key(genre)
    bpm_range, table_instrument, _fx, table_mood, table_production, _nb, _guards = GENRE_TABLE[genre_key]

    mood = inp["mood"] or table_mood
    if genre == "pop" and mood in POP_REFINEMENT:
        refined = POP_REFINEMENT[mood]
        warnings.append(f"넓은 장르 'pop'을 서브장르 '{refined}'로 정제 (장르는 구체적으로)")
        genre = refined

    # 보컬: 입력 > 바이블 음역 > 기본 female (보컬 지시 누락은 실패 패턴 3 — 항상 명시)
    vocal = inp["vocal"]
    vocal_range = None
    timbre = None
    if bible:
        vocal_range = bible["vocal"]["range_name"]
        timbre = " ".join(bible["vocal"]["timbre_keywords"])
        if vocal is None:
            vocal = RANGE_TO_GENDER.get(vocal_range, "female")
    if vocal is None:
        vocal = "female"
    if vocal == "rap" and genre_key not in ("hip-hop",) and not inp["genre"]:
        genre, genre_key = "hip-hop", "hip-hop"
        bpm_range, table_instrument, _fx, _m, table_production, _nb, _guards = GENRE_TABLE[genre_key]
        warnings.append("랩 보컬에 맞춰 장르를 hip-hop으로 조정")

    # BPM: 입력 > 바이블 범위 중앙값 > 장르 범위+무드 이동 (범위 내 클램프)
    if inp["bpm"]:
        bpm = inp["bpm"]
    elif bible:
        bpm = (bible["bpm"]["min"] + bible["bpm"]["max"]) // 2
    else:
        lo, hi = bpm_range
        bpm = max(lo, min(hi, (lo + hi) // 2 + MOOD_BPM_SHIFT.get(mood, 0)))
    if bible and not (bible["bpm"]["min"] <= bpm <= bible["bpm"]["max"]):
        clamped = max(bible["bpm"]["min"], min(bible["bpm"]["max"], bpm))
        warnings.append(f"BPM {bpm}이 바이블 범위 {bible['bpm']['min']}~{bible['bpm']['max']} 밖이라 {clamped}로 조정")
        bpm = clamped

    # 악기: 바이블 모티프 > 장르 기본. 바이블 금지 요소와 겹치면 교체.
    instrument = bible["motif"]["instrument"] if bible else table_instrument
    forbidden = list(bible["forbidden"]) if bible else []
    if any(_stem_hit(f, instrument) for f in forbidden):
        warnings.append(f"악기 '{instrument}'가 바이블 금지 요소와 겹쳐 장르 기본 악기로 교체")
        instrument = table_instrument
        if any(_stem_hit(f, instrument) for f in forbidden):
            instrument = "piano"

    production = table_production
    if vocal == "instrumental" and "vocal" in production:
        production = "wide polished mix with plate reverb"

    # 효과 태그: 장르 2 + 무드 1~2 (사전 내 유효 태그만)
    effects = []
    for tag in EFFECT_TAGS_BY_GENRE.get(genre_key, [])[:2] + EFFECT_TAGS_BY_MOOD.get(mood, [])[:2]:
        if any(_stem_hit(f, tag) for f in forbidden):
            warnings.append(f"효과 태그 '{tag}'가 바이블 금지 요소와 겹쳐 제외")
            continue
        if tag not in effects:
            effects.append(tag)

    title = sanitize_text(inp["title"] or "", warnings, "title") if inp["title"] else ""
    if not title:
        title = topic if len(topic) <= 30 else topic[:30].strip()
    profile = VERSION_PROFILES[inp["version"]]
    if len(title) > profile["title_limit"]:
        warnings.append(f"제목이 {inp['version']} 제한 {profile['title_limit']}자를 초과해 절단")
        title = title[:profile["title_limit"]].strip()

    hook = sanitize_text(inp["hook"] or "", warnings, "hook") if inp["hook"] else ""
    if not hook:
        hook = character or (topic.split()[0] if topic.split() else FALLBACK_TOPIC[inp["language"]])
    topic_short = topic if len(topic) <= 12 else topic[:12].strip()

    return {
        "topic": topic, "topic_short": topic_short, "title": title, "hook": hook,
        "character": character, "bible": bible, "genre": genre, "genre_key": genre_key,
        "mood": mood, "vocal": vocal, "vocal_range": vocal_range, "timbre": timbre,
        "language": inp["language"], "length": inp["length"], "bpm": bpm,
        "version": inp["version"], "profile": profile,
        "instrument": instrument, "production": production, "effects": effects,
        "forbidden": forbidden, "extra_tags": inp["extra_tags"], "avoid": inp["avoid"],
        "pronunciation_fixes": inp["pronunciation_fixes"],
        "code_switching": inp["code_switching"], "kpop_switchup": inp["kpop_switchup"],
        "input": inp,
    }


def vocal_descriptor(ctx):
    """보컬 3층 구조: 음색(character) + 음역 + 전달(delivery) (RESEARCH §3.1)."""
    vocal = ctx["vocal"]
    if vocal == "instrumental":
        return "instrumental"
    if vocal == "duet":
        return "male-female duet vocals with layered harmonies"
    if vocal == "choir":
        return "full choir vocals with harmonies"
    if vocal == "group":
        return "layered group vocals with gang harmonies"
    if vocal == "rap":
        return "rap vocal with rhythmic flow"
    timbre = ctx["timbre"] or MOOD_TIMBRE.get(ctx["mood"], "clear")
    rng = f"{ctx['vocal_range']} " if ctx["vocal_range"] else ""
    delivery = VOCAL_DELIVERY.get(ctx["mood"], "with expressive delivery")
    return f"{timbre} {rng}{vocal} vocal {delivery}"


def build_style_slots(ctx, warnings, exclude_sink):
    """태그 순서 = 가중치: (언어) → Genre → Mood → Instruments → Vocals → Production → BPM."""
    slots = []
    lang_tag = LANGUAGE_TAGS.get(ctx["language"])
    if lang_tag and ctx["vocal"] != "instrumental":
        slots.append(("language", lang_tag))
    slots.append(("genre", ctx["genre"]))
    slots.append(("mood", ctx["mood"]))
    slots.append(("instrument", ctx["instrument"]))
    slots.append(("vocal", vocal_descriptor(ctx)))
    slots.append(("production", ctx["production"]))
    slots.append(("bpm", f"{ctx['bpm']} BPM"))
    for raw in ctx["extra_tags"]:
        cleaned = sanitize_tag(raw, warnings, "extra_tags", exclude_sink)
        if cleaned:
            slots.append(("extra", cleaned))
    slots = dedup_slots(slots, warnings)
    slots = resolve_conflicts(slots, warnings)
    slots = trim_slots(slots, ctx["profile"], warnings)
    return slots


def build_style_conversational(ctx):
    """v4.5 대화형 서술문 스타일."""
    lang = {"ko": "Sung in Korean. ", "ja": "Sung in Japanese. ", "en": ""}[ctx["language"]]
    if ctx["vocal"] == "instrumental":
        vocal_part = "fully instrumental, no singing"
    else:
        vocal_part = f"with {vocal_descriptor(ctx)}"
    return (f"{lang}A {ctx['mood']} {ctx['genre']} track at {ctx['bpm']} BPM, "
            f"built around {ctx['instrument']}, {vocal_part}. "
            f"The arrangement grows from a quiet verse into a soaring chorus, "
            f"finished with {ctx['production']}. "
            f"Theme: {ctx['topic']}.")


def build_style_brief(ctx):
    """v6 프로듀서 브리프: 동사로 역할·에너지 변화·보컬 배치·엔딩을 서술 (RESEARCH §1.4, §7.2)."""
    lang = {"ko": "Sung in Korean. ", "ja": "Sung in Japanese. ", "en": ""}[ctx["language"]]
    inst = ctx["instrument"]
    if ctx["vocal"] == "instrumental":
        vocal_sentence = ("Fully instrumental arrangement: the lead melody carries the theme "
                          "in the foreground, with no singing at any point.")
        placement = "Keep the lead melody clearly in front of the accompaniment."
    else:
        vocal_sentence = (f"{vocal_descriptor(ctx).capitalize()}: close and conversational "
                          f"in the verses, full voice with harmonies on the hook in the chorus.")
        placement = "Close-miked vocal clearly above the band, crisp transients."
    return (f"{lang}{ctx['mood'].capitalize()} {ctx['genre']}, around {ctx['bpm']} BPM. "
            f"{inst.capitalize()} carries the verse and opens up in the chorus; "
            f"the rhythm stays light in the verses and hits full in the chorus. "
            f"{vocal_sentence} {placement} "
            f"Mix character: {ctx['production']}. "
            f"Complete every written lyric before a short outro and a clean final stop.")


def build_exclude(ctx, warnings, exclude_sink):
    """Exclude Styles: 평문 1~5개, Style과 모순 금지 (RESEARCH §3.3)."""
    terms = []

    def add(term, why):
        t = re.sub(r"^(no|without|not)\s+", "", term.strip().lower())
        if not t:
            return
        if t in terms:
            return
        terms.append(t)

    for term in exclude_sink:
        add(term, "extra_tags 부정 이동")
    for term in ctx["avoid"]:
        cleaned = sanitize_text(term, warnings, "avoid")
        if cleaned:
            add(cleaned, "사용자 avoid")
    for term in ctx["forbidden"]:
        add(term, "바이블 금지 요소")
    if ctx["vocal"] == "instrumental":
        for term in ("vocals", "singing", "humming"):
            add(term, "인스트루멘털 보컬 차단")
    elif ctx["vocal"] == "female":
        add("male vocals", "성별 잠금")
    elif ctx["vocal"] == "male":
        add("female vocals", "성별 잠금")
    for term in GENRE_TABLE[ctx["genre_key"]][6]:
        add(term, "장르 드리프트 가드")

    # Style이 요구하는 것을 Exclude하지 않는다 (모순 검사)
    style_text = ctx.get("_style_for_exclude", "")
    kept = []
    for term in terms:
        if _term_contradicts_style(term, style_text) and term not in ("vocals", "singing", "humming"):
            warnings.append(f"Exclude '{term}'가 Style 내용과 모순이라 제외")
            continue
        kept.append(term)
    if len(kept) > 5:
        warnings.append(f"Exclude가 {len(kept)}개라 상한 5개로 축소 (많을수록 희석됨)")
        kept = kept[:5]
    return kept


POSITIVE_SUBSTITUTIONS = [
    # (Exclude 패턴, 긍정 치환 태그 목록) — Exclude 필드가 없을 때 공간을 긍정으로 채운다
    # 구체 패턴(off-key vocals 등)이 일반 패턴(vocals → instrumental)보다 먼저 와야 한다.
    # 일반 패턴이 먼저 걸리면 "off-key vocals"가 pitch-perfect가 아닌 instrumental로 잘못 바뀐다.
    (r"female vocals?", ["confident male lead vocal"]),
    (r"male vocals?", ["confident female lead vocal"]),
    (r"off[- ]?key", ["pitch-perfect vocal"]),
    (r"autotune|auto[- ]?tune", ["natural unprocessed vocal"]),
    (r"scream|growl|shout", ["smooth melodic vocal"]),
    (r"choir|chorus vocals?", ["solo lead vocal"]),
    (r"trap hi[- ]?hats?|hi[- ]?hats?", ["live acoustic drums"]),
    (r"edm|drops?", ["orchestral arrangement"]),
    (r"distort", ["clean warm tone"]),
    (r"lo[- ]?fi", ["polished studio recording"]),
    (r"\brap(ping)?\b", ["melodic singing"]),
    (r"synth|electronic", ["acoustic instruments"]),
    (r"muddy|muffled", ["crisp clear mix"]),
    (r"reverb", ["dry intimate recording"]),
    (r"\b(vocals?|singing|humming|lyrics)\b", ["instrumental"]),
]

# 치환 태그를 새 디스크립터로 얹으면 상한 7개에 걸려 BPM 같은 핵심 슬롯이 밀린다.
# 그래서 보컬 품질 태그는 보컬 디스크립터에 접두로 녹이고, 악기·프로덕션 태그는
# 해당 슬롯에 "with/and"로 이어 붙여 디스크립터 수를 늘리지 않는다.
VOCAL_MERGE_PREFIX = {
    "pitch-perfect vocal": "pitch-perfect ",
    "natural unprocessed vocal": "natural unprocessed ",
    "smooth melodic vocal": "smooth melodic ",
    "melodic singing": "melodic ",
}
INSTRUMENT_MERGE_TAGS = {"live acoustic drums", "acoustic instruments"}
PRODUCTION_MERGE_TAGS = {
    "clean warm tone", "polished studio recording",
    "crisp clear mix", "dry intimate recording",
}


def _slot_index(slots, slot_name):
    for i, (s, _t) in enumerate(slots):
        if s == slot_name:
            return i
    return None


def _substitution_covered(tag, slots):
    """치환 태그가 이미 기존 슬롯에 담겨 있으면 True (중복 디스크립터 방지)."""
    vocal_i = _slot_index(slots, "vocal")
    vocal = slots[vocal_i][1].lower() if vocal_i is not None else ""
    all_text = ", ".join(t for _s, t in slots).lower()
    if tag == "confident male lead vocal":
        return "male vocal" in vocal
    if tag == "confident female lead vocal":
        return "female vocal" in vocal
    if tag == "orchestral arrangement":
        return "orchestral" in all_text
    if tag == "solo lead vocal":
        return bool(vocal) and not any(w in vocal for w in ("choir", "group", "duet"))
    if tag == "instrumental":
        return vocal == "instrumental"
    return tag.lower() in all_text


def _merge_substitution(tag, slots):
    """치환 태그를 기존 슬롯에 녹인다. 녹였으면 True."""
    if tag in VOCAL_MERGE_PREFIX:
        i = _slot_index(slots, "vocal")
        if i is not None and slots[i][1] != "instrumental":
            prefix = VOCAL_MERGE_PREFIX[tag]
            if not slots[i][1].lower().startswith(prefix.strip()):
                slots[i] = ("vocal", prefix + slots[i][1])
            return True
        return False
    if tag in INSTRUMENT_MERGE_TAGS:
        i = _slot_index(slots, "instrument")
        if i is not None:
            if tag not in slots[i][1].lower():
                slots[i] = ("instrument", f"{slots[i][1]} with {tag}")
            return True
        return False
    if tag in PRODUCTION_MERGE_TAGS:
        i = _slot_index(slots, "production")
        if i is not None:
            if tag not in slots[i][1].lower():
                joiner = " and " if " with " in slots[i][1] else " with "
                slots[i] = ("production", f"{slots[i][1]}{joiner}{tag}")
            return True
        return False
    return False


def positive_substitutions_for(term):
    """Exclude 항목 하나를 긍정 치환 태그 목록으로 바꾼다. 사전에 없으면 빈 목록."""
    t = term.lower()
    for pattern, tags in POSITIVE_SUBSTITUTIONS:
        if re.search(pattern, t):
            return list(tags)
    return []


def apply_no_exclude(ctx, slots, exclude, warnings):
    """Exclude 없는 모드: Exclude 항목을 긍정 치환 태그로 바꿔 슬롯에 녹인다.

    반환: (새 슬롯, 치환 기록 목록 [(원본, [태그...]), ...])
    """
    substitutions = []
    new_slots = list(slots)
    existing = {t.lower() for _s, t in new_slots}
    for term in exclude:
        tags = positive_substitutions_for(term)
        if not tags:
            warnings.append(f"Exclude '{term}'는 긍정 치환 사전에 없어 생략 (원하는 요소를 직접 명시 권장)")
            substitutions.append((term, []))
            continue
        added = []
        for tag in tags:
            if tag.lower() in existing:
                continue
            # 이미 담긴 치환(예: 보컬 슬롯에 male vocal 명시)은 중복으로 얹지 않는다.
            # 보컬 품질·악기·프로덕션 치환은 기존 슬롯에 녹여 BPM 등 핵심 슬롯을 지킨다.
            if _substitution_covered(tag, new_slots) or _merge_substitution(tag, new_slots):
                existing.add(tag.lower())
                added.append(tag)
                continue
            slot = "vocal" if "vocal" in tag or "singing" in tag else "production"
            new_slots.append((slot, tag))
            existing.add(tag.lower())
            added.append(tag)
        substitutions.append((term, added))
    new_slots = dedup_slots(new_slots, warnings)
    new_slots = resolve_conflicts(new_slots, warnings)
    new_slots = trim_slots(new_slots, ctx["profile"], warnings)
    return new_slots, substitutions


def build_song(inp, bibles, no_exclude=False):
    warnings = []
    exclude_sink = []
    ctx = prepare_context(inp, bibles, warnings)
    profile = ctx["profile"]

    slots = build_style_slots(ctx, warnings, exclude_sink)
    descriptor_style = ", ".join(t for _s, t in slots)
    ctx["_style_for_exclude"] = descriptor_style

    exclude = build_exclude(ctx, warnings, exclude_sink)
    substitutions = []
    if no_exclude:
        slots, substitutions = apply_no_exclude(ctx, slots, exclude, warnings)
        descriptor_style = ", ".join(t for _s, t in slots)
        exclude = []

    if profile["style_kind"] == "conversational":
        style = build_style_conversational(ctx)
        if substitutions:
            extra = ", ".join(t for _o, tags in substitutions for t in tags)
            if extra:
                style = style.rstrip(".") + f", featuring {extra}."
    elif profile["style_kind"] == "brief":
        style = build_style_brief(ctx)
        if substitutions:
            extra = ", ".join(t for _o, tags in substitutions for t in tags)
            if extra:
                style = style + f" Feature {extra} throughout."
    else:
        style = descriptor_style
    if len(style) > profile["style_limit"]:
        warnings.append(f"스타일 프롬프트가 {ctx['version']} 제한 {profile['style_limit']}자를 초과해 절단")
        style = style[:profile["style_limit"]].rstrip(" ,")

    lyrics, structure = build_lyrics(ctx)
    if len(lyrics) > profile["lyrics_limit"]:
        warnings.append(f"가사가 {ctx['version']} 제한 {profile['lyrics_limit']}자를 초과합니다")

    bible_meta = None
    if ctx["bible"]:
        b = ctx["bible"]
        bible_meta = {
            "character": b["character"], "genre": b["genre"],
            "bpm_range": [b["bpm"]["min"], b["bpm"]["max"]],
            "timbre_keywords": b["vocal"]["timbre_keywords"],
            "vocal_range": b["vocal"]["range_name"],
            "motif_instrument": b["motif"]["instrument"],
            "motif_phrase": b["motif"]["phrase"],
            "forbidden": b["forbidden"],
        }

    guide = build_guide(ctx)
    return {
        "title": ctx["title"],
        "version": ctx["version"],
        "style_prompt": style,
        "descriptor_style": descriptor_style,
        "descriptors": [t for _s, t in slots],
        "lyrics_skeleton": lyrics,
        "effect_tags": ctx["effects"],
        "exclude_styles": exclude,
        "no_exclude_mode": no_exclude,
        "positive_substitutions": [{"excluded": o, "positive": tags} for o, tags in substitutions],
        "structure": structure,
        "suno_fields": {
            "title": ctx["title"],
            "style_of_music": style,
            "lyrics": lyrics,
            "exclude_styles": ", ".join(exclude),
            "instrumental_toggle": ctx["vocal"] == "instrumental",
        },
        "meta": {
            "topic": ctx["topic"], "genre": ctx["genre"], "genre_key": ctx["genre_key"],
            "mood": ctx["mood"], "vocal": ctx["vocal"], "language": ctx["language"],
            "length": ctx["length"], "bpm": ctx["bpm"], "character": ctx["character"],
            "instrument": ctx["instrument"], "production": ctx["production"],
            "code_switching": ctx["code_switching"], "kpop_switchup": ctx["kpop_switchup"],
            "bible": bible_meta, "input": inp,
        },
        "warnings": warnings,
        "guide": guide,
    }


def build_guide(ctx):
    profile = ctx["profile"]
    lines = [
        f"버전 프로파일: {ctx['version']} — {profile['note']}",
        f"글자 수 제한: Style {profile['style_limit']}자 / Lyrics {profile['lyrics_limit']}자 / "
        f"Title {profile['title_limit']}자 (초과분은 경고 없이 잘리므로 핵심을 앞에 배치)",
        "태그 순서 = 가중치: (sung in 언어) → Genre → Mood → Instruments → Vocals → Production → BPM",
        "디스크립터 sweet spot 4~7개. 8개 이상은 희석·무시됨.",
        "구조 태그는 Lyrics 박스에만 (자기 줄 + 앞뒤 빈 줄). 괄호 ( )는 백킹보컬·애드립처럼 불러지는 내용.",
        "부정은 Style이 아니라 Exclude Styles에 평문 1~5개 (Style 안 'no …'는 v6에서 역효과).",
        "믹싱은 품질 판정어(professional/mastered)가 아니라 소리 묘사(plate reverb, punchy snare)로.",
        "같은 프롬프트로 3회 생성해 고르고, 한 번에 한 재료만 바꿔 실험할 것.",
    ]
    if ctx["language"] == "ko":
        lines.append("한국어: 한글 원문 유지 + 'sung in Korean' 첫 태그. 계속 틀리는 단어만 "
                     "pronunciation_fixes로 음절 하이픈 교정 (예: 사랑해 -> Sa-rang-hae). 받침은 떨어지기 쉬우니 주의.")
    if ctx["language"] == "ja":
        lines.append("일본어: 가나/한자 혼합 원문 유지. 촉음(っ)과 장음 붕괴 주의 — 늘인 모음은 두 번 써서 길이 확보.")
    if ctx["version"] == "v6":
        lines.append("v6 설정: Variety 0, Style Influence 70~85% 권장. 파이프 큐와 [End | clean ending] 사용.")
    if ctx["vocal"] == "instrumental":
        lines.append("인스트루멘털: Suno Instrumental 토글을 켜고 Exclude의 vocals 차단을 함께 사용할 것.")
    if ctx["genre_key"] == "k-pop":
        lines.append("K-Pop: 스위치업은 섹션별 큐(파이프 큐)로, 그룹보컬은 vocal=group, "
                     "한·영 코드스위칭은 code_switching=true로 코러스 훅만 영어로 분리.")
    if ctx["bible"]:
        b = ctx["bible"]
        lines.append(f"바이블 연동: {b['character']} — 모티프 '{b['motif']['instrument']}', "
                     f"BPM {b['bpm']['min']}~{b['bpm']['max']}, 금지 요소는 Exclude로 이동.")
    lines.append("가사 골격의 각 줄은 6~12음절 기준으로 작성됨. 내용을 바꿀 때도 음절 수와 후렴 반복(전문 재사용)을 유지할 것.")
    return lines


# ---------------------------------------------------------------- 린터 + 검수
def lint_song(style, lyrics, exclude, version):
    """실패 4대 패턴 + 버전 규칙 린트. [(level, code, message)] 반환."""
    issues = []

    def err(code, msg): issues.append(("ERROR", code, msg))
    def warn(code, msg): issues.append(("WARN", code, msg))
    def info(code, msg): issues.append(("INFO", code, msg))

    profile = VERSION_PROFILES[version]
    descriptors = split_descriptors(style)
    style_low = style.lower()

    # 글자 수 (버전별 하드 리밋 — 초과분 조용히 잘림)
    if len(style) > profile["style_limit"]:
        err("STYLE_OVER_LIMIT", f"스타일이 {len(style)}자로 {version} 제한 {profile['style_limit']}자 초과 — 초과분은 잘립니다.")
    elif len(style) > STYLE_SOFT_TARGET:
        warn("STYLE_LONG", f"스타일이 {len(style)}자입니다. 실전 유효 구간은 앞 200~800자입니다.")
    if len(lyrics) > profile["lyrics_limit"]:
        err("LYRICS_OVER_LIMIT", f"가사가 {len(lyrics)}자로 {version} 제한 {profile['lyrics_limit']}자 초과.")

    # 실패 2: 태그 과부하 (디스크립터 프로파일만)
    if profile["style_kind"] == "descriptors":
        n = len(descriptors)
        if n > 10:
            err("TAG_OVERLOAD", f"디스크립터가 {n}개입니다. 8개 이상은 무시·희석됩니다 (sweet spot 4~7).")
        elif n > 7:
            warn("TAG_OVERLOAD", f"디스크립터가 {n}개입니다. sweet spot 4~7개를 권장합니다.")
        elif n < 4:
            warn("TAG_TOO_FEW", f"디스크립터가 {n}개로 적습니다. 4~7개가 sweet spot입니다.")
        genre_hits = [g for g in GENRE_TABLE if re.search(rf"(?<![A-Za-z]){re.escape(g)}(?![A-Za-z])", style_low)]
        if len(genre_hits) >= 3:
            warn("GENRE_OVERLOAD", f"장르가 {len(genre_hits)}개 감지됩니다. 주 장르 1 + 융합 1까지만 권장합니다.")

    # 실패 1: 모순 쌓기
    for ha, hb, msg in _conflict_hits(descriptors if profile["style_kind"] == "descriptors" else [style]):
        err("CONTRADICTION", f"모순 감지: {msg} ({ha} vs {hb})")

    # 실패 3: 보컬 지시 누락
    has_vocal = bool(re.search(r"(vocal|vocals|singing|choir|rap|instrumental|보컬|연주곡)", style_low))
    if not has_vocal:
        err("VOCAL_MISSING", "보컬/인스트루멘털 지시가 없습니다. 원하지 않는 보컬이 나올 수 있습니다.")

    # 실패 4: 추상적 형용사·품질 판정어
    for banned in BANNED_QUALITY_WORDS:
        if banned in style_low:
            warn("QUALITY_WORD", f"품질 판정어 '{banned}'는 효과가 없습니다. 소리 묘사(plate reverb, punchy snare 등)로 바꾸세요.")
    has_concrete = bool(re.search(r"(piano|guitar|synth|strings|drums|bass|brass|reverb|snare|arpeggio|accordion|harp|pads|808)", style_low))
    for abstract, suggestion in ABSTRACT_WORDS.items():
        if re.search(rf"(?<![A-Za-z]){abstract}(?![A-Za-z])", style_low) and not has_concrete:
            warn("ABSTRACT_WORD", f"추상 형용사 '{abstract}'만으로는 소리가 정해지지 않습니다. 예: '{suggestion}'")

    # 구조 태그가 Style에 들어감 / 부정어가 Style에 있음
    if re.search(r"\[(verse|chorus|intro|bridge|outro)", style_low):
        err("STRUCT_IN_STYLE", "구조 태그가 Style에 있습니다. 구조 태그는 Lyrics 박스에 넣으세요.")
    if re.search(r"(?<![A-Za-z])no\s+\w+", style_low):
        lvl = err if version == "v6" else warn
        lvl("NEGATIVE_IN_STYLE", "Style 안의 'no …' 부정어는 역효과가 날 수 있습니다. Exclude Styles로 옮기세요.")

    # 언어 태그 누락 (한글 가사인데 sung in Korean 없음)
    hangul = sum(1 for ch in lyrics if "가" <= ch <= "힣")
    kana = sum(1 for ch in lyrics if "ぁ" <= ch <= "ヶ")
    is_instrumental = "instrumental" in style_low
    if hangul > 20 and "korean" not in style_low and not is_instrumental:
        warn("LANG_TAG_MISSING", "한글 가사인데 언어 태그가 없습니다. Style 첫 태그로 'sung in Korean'을 넣으세요.")
    if kana > 20 and "japanese" not in style_low and not is_instrumental:
        warn("LANG_TAG_MISSING", "일본어 가사인데 언어 태그가 없습니다. Style 첫 태그로 'sung in Japanese'를 넣으세요.")

    # Exclude 규칙
    if exclude:
        if len(exclude) > 5:
            warn("EXCLUDE_TOO_MANY", f"Exclude가 {len(exclude)}개입니다. 1~5개(2~3개 권장)만 쓰세요.")
        for term in exclude:
            if re.match(r"^(no|without|not)\s+", term.strip().lower()):
                warn("EXCLUDE_NEGATIVE", f"Exclude '{term}'에 부정어가 있습니다. 평문으로 쓰세요 (예: 'autotune').")
            if _term_contradicts_style(term, style) and term.strip().lower() not in ("vocals", "singing", "humming"):
                warn("EXCLUDE_CONTRADICTION", f"Exclude '{term}'가 Style 내용과 모순입니다.")

    # 가사 린트: 반복 약어, 괄호 지시, 숫자·약어, 음절 수, [End]
    if re.search(r"\[(chorus|verse)\s*x\s*\d+\]", lyrics, re.IGNORECASE):
        warn("REPEAT_ABBREV", "[Chorus x2] 같은 반복 약어는 불안정합니다. 코러스 전문을 다시 붙여넣으세요.")
    for line in lyrics.splitlines():
        s = line.strip()
        m = re.match(r"^\((.+)\)$", s)
        if m and re.search(r"(piano|guitar|beat|drums|synth|bass|groove|drop)", m.group(1), re.IGNORECASE):
            warn("PAREN_DIRECTIVE", f"괄호 안 지시 '{s}'는 불러질 수 있습니다. 지시는 대괄호/파이프 큐로 옮기세요.")
        if re.search(r"\b(19|20)\d{2}\b", s) or re.search(r"(?<![A-Za-z])(AI|DJ|OK)(?![A-Za-z])", s):
            warn("PHONETIC_SPELLING", f"숫자·약어는 소리대로 쓰세요: '{s[:30]}' (예: 2026 -> twenty twenty-six, AI -> A-I)")
    language = "ko" if hangul > 20 else ("ja" if kana > 20 else "en")
    bad_syll = []
    for i, line in enumerate(lyrics.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("[") or s.startswith("*"):
            continue
        n = count_syllables(s, language)
        if n and (n < 4 or n > 16):
            bad_syll.append(i)
    if bad_syll:
        warn("SYLLABLE_RANGE", f"음절 수가 6~12에서 크게 벗어난 줄이 있습니다: {bad_syll[:5]}행 (보컬 정렬 최적 6~12음절)")
    word_count = len(re.findall(r"\S+", re.sub(r"\[[^\]]+\]", "", lyrics)))
    if language == "en" and word_count > 350:
        warn("LYRICS_WORDY", f"가사가 {word_count}단어로 깁니다. 200~350단어를 권장합니다.")
    if version == "v6" and "[end" not in lyrics.lower():
        warn("END_TAG_MISSING", "v6에서는 마지막에 [End | clean ending]을 붙이면 마지막 가사 잘림을 막습니다.")
    if profile["style_kind"] == "brief":
        if "verse" not in style_low or "chorus" not in style_low:
            warn("BRIEF_INCOMPLETE", "v6 브리프에는 벌스→코러스 에너지 변화 서술이 필요합니다.")
        if not re.search(r"(stop|ending|outro|finish|end)", style_low):
            warn("BRIEF_NO_ENDING", "v6 브리프 마지막에 곡의 끝맺음을 명시하세요.")
    return issues


def run_check(style, lyrics, exclude, version, strict=False, descriptor_style=None):
    """suno_checker + 자체 린터 통합 검수. (issues, checker_stats, notes) 반환.

    suno_checker는 콤마 태그 체계 기준이므로, v4.5 대화형·v6 브리프처럼 서술형
    스타일은 디스크립터 버전(descriptor_style)으로 태그 의미(충돌·중복·아티스트)를
    검수하고, 실제 제출 문장은 자체 린터가 검사한다.
    """
    normalized, notes = normalize_lyrics_for_checker(lyrics)
    checker_style = descriptor_style if descriptor_style else style
    if descriptor_style and descriptor_style != style:
        notes.append("서술형 스타일: 태그 의미 검수는 디스크립터 버전으로 수행 (문장은 린터가 검사)")
    checker_issues, stats = CHECKER.check(normalized, checker_style, strict=strict)
    lint_issues = lint_song(style, lyrics, exclude, version)
    # checker와 린터의 모순 중복 보고 정리: checker STYLE_CONFLICT가 있으면 린터 CONTRADICTION 중
    # 같은 사유는 유지하되, 종료 판정은 ERROR 존재 여부로 동일하므로 그대로 둔다.
    return checker_issues + lint_issues, stats, notes


# ---------------------------------------------------------------- 토너먼트 연동 변형
def build_tournament_base(ctx):
    """토너먼트 base.json 구성. 요소 순서·디스크립터 수 규칙을 연구 기준으로 맞춘다."""
    genre_key = ctx["genre_key"]
    bpm_lo, bpm_hi = GENRE_TABLE[genre_key][0]
    if ctx["bible"]:
        bpm_lo = max(bpm_lo, ctx["bible"]["bpm"]["min"])
        bpm_hi = min(bpm_hi, ctx["bible"]["bpm"]["max"])
        if bpm_lo >= bpm_hi:
            bpm_lo, bpm_hi = ctx["bible"]["bpm"]["min"], ctx["bible"]["bpm"]["max"]
    bpm_pool = sorted({bpm_lo, ctx["bpm"], bpm_hi})
    vocal_base = {"female": "female vocal", "male": "male vocal", "duet": "duet vocal",
                  "choir": "choir", "group": "group vocals", "rap": "rap vocal",
                  "instrumental": "instrumental"}[ctx["vocal"]]
    elements = {
        "genre": ctx["genre"],
        "mood": ctx["mood"],
        "instrument": ctx["instrument"],
        "vocal": vocal_base,
        "tempo": f"{ctx['bpm']} BPM",
        "texture": ctx["production"],
    }
    pools = {
        "genre": [ctx["genre"]] + [g for g in GENRE_TABLE[genre_key][5] if g != ctx["genre"]],
        "mood": [ctx["mood"]] + MOOD_NEIGHBORS.get(ctx["mood"], []),
        "tempo": [f"{b} BPM" for b in bpm_pool],
        "texture": [ctx["production"]] + [p for p in PRODUCTION_PHRASES if p != ctx["production"]][:4],
    }
    fixed = []
    extra_tags = []
    lang_tag = LANGUAGE_TAGS.get(ctx["language"])
    if lang_tag and ctx["vocal"] != "instrumental":
        extra_tags.append(lang_tag)
    if ctx["bible"]:
        # 바이블 정체성(모티프 악기·보컬 음색)은 고정하고 나머지만 실험한다.
        # 음색은 보컬 요소에 접어 디스크립터 수를 sweet spot(7개) 안에 유지한다.
        fixed = ["instrument", "vocal"]
        if ctx["vocal"] in ("female", "male") and ctx["timbre"]:
            vocal_base = f"{ctx['timbre']} {ctx['vocal_range']} {ctx['vocal']} vocal"
            elements["vocal"] = vocal_base
        pools["instrument"] = [ctx["instrument"]]
        pools["vocal"] = [vocal_base]
    else:
        pools["instrument"] = [ctx["instrument"], "piano", "bright synth", "acoustic guitar",
                               "strings", "electric guitar"]
        pools["vocal"] = [vocal_base, "female vocal", "male vocal", "duet vocal", "choir"]
    return {
        "title": f"{ctx['title']} — Suno 프롬프트 토너먼트",
        "lyrics_theme": ctx["topic"],
        "elements": elements,
        "pools": pools,
        "fixed": fixed,
        "extra_tags": extra_tags,
    }


def reorder_variant_style(variant, ctx):
    """토너먼트 변형 스타일을 연구 순서(언어→Genre→Mood→Instruments→Vocals→Production→BPM)로 재배열."""
    e = variant["elements"]
    parts = []
    lang_tag = LANGUAGE_TAGS.get(ctx["language"])
    if lang_tag and e.get("vocal") != "instrumental":
        parts.append(lang_tag)
    for key in ("genre", "mood", "instrument", "vocal", "texture", "tempo"):
        if e.get(key):
            parts.append(e[key])
    for tag in ctx.get("_variant_extra", []):
        if tag != lang_tag:
            parts.append(tag)
    return ", ".join(parts)


def generate_variants(inp, bibles, n, seed):
    tournament = _load_module("prompt_tournament", TOURNAMENT_PATH)
    warnings = []
    ctx = prepare_context(inp, bibles, warnings)
    base_dict = build_tournament_base(ctx)
    ctx["_variant_extra"] = base_dict["extra_tags"]
    try:
        base = tournament.parse_base(base_dict)
        data = tournament.generate_variants(base, n, seed)
    except tournament.InputError as e:
        raise InputError(str(e))
    lyrics, _structure = build_lyrics(ctx)
    normalized, _notes = normalize_lyrics_for_checker(lyrics)
    pass_count = 0
    for v in data["variants"]:
        v["style_prompt"] = reorder_variant_style(v, ctx)
        issues, _stats = CHECKER.check(normalized, v["style_prompt"])
        errors = [i for i in issues if i[0] == "ERROR"]
        v["checker_pass"] = not errors
        v["checker_errors"] = [f"{c}: {m}" for _l, c, m in errors]
        pass_count += 1 if not errors else 0
    data["optimizer"] = {
        "version": ctx["version"], "character": ctx["character"],
        "language": ctx["language"], "checker_pass": f"{pass_count}/{len(data['variants'])}",
        "warnings": warnings,
        "note": "우승 프롬프트는 suno_optimizer build로 재조립해 버전 프로파일·Exclude를 적용할 것",
    }
    data["base_json"] = base_dict
    return data


# ---------------------------------------------------------------- CLI
def _input_from_args(args):
    data = {}
    if getattr(args, "input", None):
        if args.input == "-":
            try:
                data = json.loads(sys.stdin.read())
            except json.JSONDecodeError as e:
                raise InputError(f"표준입력 JSON 파싱 실패: {e}")
        else:
            data = load_json_file(args.input)
    overrides = {
        "topic": args.topic, "title": args.title, "genre": args.genre,
        "mood": args.mood, "vocal": args.vocal, "language": args.language,
        "length": args.length, "character": args.character, "bpm": args.bpm,
        "version": args.version, "hook": args.hook,
    }
    for key, value in overrides.items():
        if value is not None:
            data[key] = value
    if args.extra_tags:
        data["extra_tags"] = [t.strip() for t in args.extra_tags.split(",") if t.strip()]
    if args.avoid:
        data["avoid"] = [t.strip() for t in args.avoid.split(",") if t.strip()]
    if args.code_switching:
        data["code_switching"] = True
    if args.kpop_switchup:
        data["kpop_switchup"] = True
    if not data:
        raise InputError("입력이 없습니다. 입력 JSON 파일이나 --topic/--character를 지정하세요.")
    return parse_input(data)


def _add_input_args(p, positional=True):
    if positional:
        p.add_argument("input", nargs="?", default=None, help="입력 JSON 파일 (또는 '-' 표준입력)")
    p.add_argument("--topic", default=None, help="주제")
    p.add_argument("--title", default=None, help="제목")
    p.add_argument("--genre", default=None, help="장르 (한국어 표기 가능)")
    p.add_argument("--mood", default=None, help="분위기 (한국어 표기 가능)")
    p.add_argument("--vocal", default=None, help="보컬: female/male/duet/choir/group/rap/instrumental")
    p.add_argument("--language", default=None, help="언어: ko/en/ja")
    p.add_argument("--length", default=None, help="길이: short/standard/long")
    p.add_argument("--character", default=None, help="캐릭터명 (바이블 연동)")
    p.add_argument("--bpm", type=int, default=None, help="BPM (40~220)")
    p.add_argument("--version", default=None, help=f"Suno 버전 프로파일: {', '.join(VERSION_PROFILES)}")
    p.add_argument("--hook", default=None, help="후렴 훅 문구")
    p.add_argument("--extra-tags", default=None, help="추가 태그 (쉼표 구분)")
    p.add_argument("--avoid", default=None, help="Exclude 후보 (쉼표 구분)")
    p.add_argument("--code-switching", action="store_true", help="코러스 훅 한·영 코드스위칭")
    p.add_argument("--kpop-switchup", action="store_true", help="K-Pop 스위치업 구조 (랩 벌스·댄스 브레이크)")
    p.add_argument("--bibles", default=None, help=f"바이블 파일 경로 (기본: {BIBLES_PATH})")


def cmd_build(args):
    inp = _input_from_args(args)
    bibles = load_bibles(args.bibles)
    result = build_song(inp, bibles, no_exclude=args.no_exclude)
    if args.out_dir:
        out = Path(args.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        write_json_file(out / "build.json", result)
        (out / "style.txt").write_text(result["style_prompt"] + "\n", encoding="utf-8")
        (out / "lyrics.txt").write_text(result["lyrics_skeleton"] + "\n", encoding="utf-8")
        (out / "exclude.txt").write_text(", ".join(result["exclude_styles"]) + "\n", encoding="utf-8")
        print(f"빌드 완료 → {out}/build.json (style.txt / lyrics.txt / exclude.txt 함께 저장)")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not args.out_dir:
        print(f"제목: {result['title']}  (버전 프로파일: {result['version']})")
        print(f"\n[Style of Music] ({len(result['style_prompt'])}자, 디스크립터 {len(result['descriptors'])}개)")
        print(result["style_prompt"])
        print(f"\n[Lyrics] ({len(result['lyrics_skeleton'])}자)")
        print(result["lyrics_skeleton"])
        if result.get("no_exclude_mode"):
            subs = "; ".join(f"{s['excluded']} → {', '.join(s['positive']) or '생략'}"
                             for s in result["positive_substitutions"])
            print(f"\n[Exclude Styles] 없음 (긍정 치환 적용: {subs})")
        else:
            print(f"\n[Exclude Styles] {', '.join(result['exclude_styles'])}")
        print(f"[효과 태그] {', '.join(result['effect_tags'])}")
        if result["warnings"]:
            print("\n[경고]")
            for w in result["warnings"]:
                print(f"  - {w}")
        print("\n다음 단계: `suno_optimizer.py check`로 검수한 뒤 Suno Custom 모드에 붙여넣으세요.")
    return 0


def _load_check_target(args):
    """check 대상 로드: build.json 또는 --lyrics/--style 조합."""
    if args.target:
        data = load_json_file(args.target, "빌드 파일")
        if not isinstance(data, dict) or "style_prompt" not in data or "lyrics_skeleton" not in data:
            raise InputError(f"빌드 파일 형식이 아닙니다 (style_prompt/lyrics_skeleton 필요): {args.target}")
        return (data["style_prompt"], data["lyrics_skeleton"],
                data.get("exclude_styles") or [], data.get("version") or DEFAULT_VERSION,
                data.get("title") or Path(args.target).name, data.get("descriptor_style"))
    if not args.lyrics:
        raise InputError("검수 대상이 없습니다. build.json 경로나 --lyrics 파일을 지정하세요.")
    lp = Path(args.lyrics)
    if not lp.exists():
        raise InputError(f"가사 파일을 찾을 수 없습니다: {lp}")
    lyrics = lp.read_text(encoding="utf-8")
    style = args.style or ""
    if args.style_file:
        sp = Path(args.style_file)
        if not sp.exists():
            raise InputError(f"스타일 파일을 찾을 수 없습니다: {sp}")
        style = sp.read_text(encoding="utf-8").strip()
    exclude = [t.strip() for t in (args.exclude or "").split(",") if t.strip()]
    return style, lyrics, exclude, normalize_version(args.version), lp.name, None


def cmd_check(args):
    style, lyrics, exclude, version, name, descriptor_style = _load_check_target(args)
    if args.version:
        version = normalize_version(args.version)
    issues, stats, notes = run_check(style, lyrics, exclude, version, strict=args.strict,
                                     descriptor_style=descriptor_style)
    errors = [i for i in issues if i[0] == "ERROR"]
    warns = [i for i in issues if i[0] == "WARN"]
    infos = [i for i in issues if i[0] == "INFO"]
    verdict = "FAIL (제출 불가)" if errors else ("PASS (경고 있음)" if warns else "PASS")
    if args.json:
        payload = {
            "file": name, "version": version, "verdict": "FAIL" if errors else "PASS",
            "exit_code": 1 if errors else 0,
            "issues": [{"level": l, "code": c, "message": m} for l, c, m in issues],
            "stats": stats, "normalization_notes": notes,
            "style_chars": len(style), "lyrics_chars": len(lyrics),
            "descriptors": len(split_descriptors(style)),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    print("=" * 64)
    print(f"Suno Optimizer 검수 — {name} (버전 프로파일: {version})")
    print("=" * 64)
    print(f"판정: {verdict}  |  ERROR {len(errors)}건 / WARN {len(warns)}건 / INFO {len(infos)}건")
    print(f"스타일: {len(style)}자 (제한 {VERSION_PROFILES[version]['style_limit']}자), "
          f"디스크립터 {len(split_descriptors(style))}개")
    print(f"가사: {len(lyrics)}자 (제한 {VERSION_PROFILES[version]['lyrics_limit']}자), "
          f"구조 태그 {stats.get('tag_counts', {})}, 후렴 {stats.get('chorus_count', 0)}회")
    for note in notes:
        print(f"  (정규화) {note}")
    print("-" * 64)
    if not issues:
        print("문제가 발견되지 않았습니다. Suno에 제출해도 좋습니다.")
    for level, code, msg in issues:
        mark = {"ERROR": "✗", "WARN": "!", "INFO": "·"}[level]
        print(f"[{mark} {level}] ({code}) {msg}")
    print("-" * 64)
    print("종료 코드: 0=통과(ERROR 없음), 1=실패(ERROR 있음)")
    return 1 if errors else 0


def cmd_variants(args):
    inp = _input_from_args(args)
    bibles = load_bibles(args.bibles)
    data = generate_variants(inp, bibles, args.n, args.seed)
    if args.base_out:
        write_json_file(args.base_out, data["base_json"])
        print(f"토너먼트 base.json 저장 → {args.base_out}")
    if args.out:
        write_json_file(args.out, data)
        print(f"변형 {len(data['variants'])}개 생성 → {args.out} "
              f"(checker 통과 {data['optimizer']['checker_pass']}, seed {args.seed})")
        for v in data["variants"]:
            mark = " (원본)" if v["is_base"] else ""
            ok = "PASS" if v["checker_pass"] else "FAIL"
            print(f"  {v['label']} [{v['id']}]{mark} [{ok}] {v['style_prompt']}")
        print(f"다음 단계: `tournament.py page {args.out} -o vote.html`로 블라인드 투표를 여세요.")
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_tags(args):
    print("효과 태그 사전 (suno_optimizer 내장)")
    if args.genre:
        key = genre_table_key(GENRE_ALIASES.get(args.genre.lower(), args.genre.lower()))
        bpm_range, instrument, effects, mood, production, _nb, guards = GENRE_TABLE[key]
        print(f"\n[장르: {key}] BPM {bpm_range[0]}~{bpm_range[1]}, 악기 {instrument}, 기본 무드 {mood}")
        print(f"  효과 태그: {', '.join(effects)}")
        print(f"  프로덕션: {production}")
        print(f"  Exclude 가드: {', '.join(guards)}")
    if args.mood:
        mood = MOOD_ALIASES.get(args.mood.lower(), args.mood.lower())
        print(f"\n[분위기: {mood}] 효과 태그: {', '.join(EFFECT_TAGS_BY_MOOD.get(mood, []))}")
        print(f"  보컬 전달: {VOCAL_DELIVERY.get(mood, '-')}, 이웃 무드: {', '.join(MOOD_NEIGHBORS.get(mood, []))}")
    if not args.genre and not args.mood:
        print("\n[장르별 효과 태그]")
        for g, tags in EFFECT_TAGS_BY_GENRE.items():
            print(f"  {g}: {', '.join(tags)}")
        print("\n[분위기별 효과 태그]")
        for m, tags in EFFECT_TAGS_BY_MOOD.items():
            print(f"  {m}: {', '.join(tags)}")
        print("\n[프로덕션 문구 — 소리 묘사만]")
        for p in PRODUCTION_PHRASES:
            print(f"  {p}")
        print(f"\n[금지 품질 판정어] {', '.join(BANNED_QUALITY_WORDS)}")
        print(f"[가사 메타태그] {', '.join(LYRIC_METATAGS)}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Suno 최적 사용 정형화 도구 (build/check/variants/tags)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("build", help="스타일 프롬프트 + 가사 골격 + Exclude 생성")
    _add_input_args(pb)
    pb.add_argument("--out-dir", default=None, help="build.json/style.txt/lyrics.txt/exclude.txt 저장 폴더")
    pb.add_argument("--json", action="store_true", help="JSON 출력")
    pb.add_argument("--no-exclude", action="store_true",
                    help="Exclude Styles 필드가 없을 때: 제외 항목을 긍정 치환 태그로 바꿔 Style에 녹인다")

    pc = sub.add_parser("check", help="suno_checker + 자체 린터 통합 검수")
    pc.add_argument("target", nargs="?", default=None, help="build.json 경로")
    pc.add_argument("--lyrics", default=None, help="가사 파일 (build.json 없이 검수할 때)")
    pc.add_argument("--style", default=None, help="스타일 프롬프트 문자열")
    pc.add_argument("--style-file", default=None, help="스타일 파일")
    pc.add_argument("--exclude", default=None, help="Exclude Styles (쉼표 구분)")
    pc.add_argument("--version", default=None, help=f"버전 프로파일: {', '.join(VERSION_PROFILES)}")
    pc.add_argument("--strict", action="store_true", help="엄격 모드 (checker 후렴 부족 등 ERROR 승격)")
    pc.add_argument("--json", action="store_true", help="JSON 출력")

    pv = sub.add_parser("variants", help="토너먼트 연동 변형 프롬프트 생성")
    _add_input_args(pv)
    pv.add_argument("-n", type=int, default=12, help="변형 수 8~16 (기본 12)")
    pv.add_argument("--seed", type=int, default=42, help="난수 시드 (기본 42)")
    pv.add_argument("-o", "--out", default=None, help="변형 JSON 저장 경로")
    pv.add_argument("--base-out", default=None, help="토너먼트 base.json 저장 경로")

    pt = sub.add_parser("tags", help="효과 태그 사전 조회")
    pt.add_argument("--genre", default=None)
    pt.add_argument("--mood", default=None)

    args = p.parse_args(argv)
    dispatch = {"build": cmd_build, "check": cmd_check, "variants": cmd_variants, "tags": cmd_tags}
    try:
        return dispatch[args.cmd](args)
    except InputError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
