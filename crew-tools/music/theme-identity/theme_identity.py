#!/usr/bin/env python3
"""theme_identity.py — 캐릭터 테마송 아이덴티티 매니저.

캐릭터별 "사운드 바이블"(보컬 음색·음역, 모티프, 장르, BPM 범위, 금지 요소)을
JSON 저장소에 등록·조회하고, 생성된 곡(WAV)을 분석해 바이블과의 일치 점수
(0~100)·이탈 지점·수정 프롬프트(Suno용)를 보고한다.

오디오 분석은 librosa가 있으면 활용하고, 없으면 numpy/scipy 기반 간이 구현
(온셋 자기상관 템포 추정, 스펙트럼 중심, 멜 필터뱅크+DCT MFCC 유사 특징)을 쓴다.

사용 예:
  python3 theme_identity.py seed                          # 캐릭터 시트에서 초기 바이블 생성
  python3 theme_identity.py bible add 리라 --genre "orchestral pop" --bpm-min 95 --bpm-max 120 \
      --timbre "bright,ethereal" --vocal-range soprano --motif-instrument "starlight harp" \
      --motif-phrase "rising star arpeggio" --forbidden "rap,distortion"
  python3 theme_identity.py bible show 리라
  python3 theme_identity.py bible list
  python3 theme_identity.py bible set-ref 리라 ref.wav    # 기준곡 음색(MFCC) 등록
  python3 theme_identity.py analyze song.wav
  python3 theme_identity.py check 리라 song.wav --tags "starlight harp, orchestral pop"
  python3 theme_identity.py check 리라 song.wav --prompt "bright soprano, harp motif" --json

저장소: 기본 bibles.json (스크립트 옆). --store 또는 환경변수 THEME_IDENTITY_STORE로 변경 가능.
WAV 외 포맷은 변환 안내 메시지를 내고 종료한다 (ffmpeg -i in.mp3 out.wav).
"""
import argparse
import json
import math
import os
import re
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_STORE = Path(os.environ.get("THEME_IDENTITY_STORE", SCRIPT_DIR / "bibles.json"))
DEFAULT_SHEETS = SCRIPT_DIR.parents[2] / "party" / "characters"

BPM_ABS_MIN, BPM_ABS_MAX = 30, 300

# ---------------------------------------------------------------- 음역 정의
VOCAL_RANGES = {
    "soprano": (261.63, 1046.50, "C4–C6"),
    "mezzo": (220.00, 880.00, "A3–A5"),
    "alto": (196.00, 783.99, "G3–G5"),
    "tenor": (130.81, 523.25, "C3–C5"),
    "baritone": (98.00, 392.00, "G2–G4"),
    "bass": (82.41, 329.63, "E2–E4"),
}
NOTE_BASE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_to_hz(note):
    """'C4', 'F#3', 'Bb5' 같은 음이름을 Hz로 변환한다. 실패 시 None."""
    m = re.fullmatch(r"([A-G])([#b]?)(-?\d+)", note.strip())
    if not m:
        return None
    semis = NOTE_BASE[m.group(1)] + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)
    midi = 12 * (int(m.group(3)) + 1) + semis
    return 440.0 * 2 ** ((midi - 69) / 12)


def parse_vocal_range(spec):
    """음역 지정(명칭 또는 'C4-C6')을 (이름, lo_hz, hi_hz)로 변환한다."""
    spec = (spec or "soprano").strip()
    if spec.lower() in VOCAL_RANGES:
        lo, hi, _ = VOCAL_RANGES[spec.lower()]
        return spec.lower(), lo, hi
    m = re.fullmatch(r"(.+?)\s*[-~]\s*(.+)", spec)
    if m:
        lo, hi = note_to_hz(m.group(1)), note_to_hz(m.group(2))
        if lo and hi and lo < hi:
            return spec.upper(), lo, hi
    raise ValueError(f"알 수 없는 음역 지정: '{spec}' (soprano/alto/tenor/bass 또는 C4-C6 형식)")


# ---------------------------------------------------------------- 음색 밴드
# 음색 키워드 -> 기대 스펙트럼 중심 대역(Hz). 바이블 대조 시 음색 점수 산정에 쓴다.
TIMBRE_BANDS = {
    "bright": (1200, 3500), "밝은": (1200, 3500), "clear": (1200, 3500), "맑은": (1200, 3500),
    "ethereal": (1000, 3000), "몽환": (1000, 3000), "dreamy": (900, 2800), "airy": (1100, 3200),
    "warm": (400, 1500), "따뜻": (400, 1500), "mellow": (350, 1300), "부드러운": (400, 1500),
    "dark": (200, 900), "어두운": (200, 900), "deep": (200, 1000),
    "powerful": (800, 2500), "강렬": (800, 2500), "strong": (800, 2500),
    "cute": (1500, 4000), "귀여운": (1500, 4000), "sweet": (1300, 3500),
    "crisp": (1500, 4000), "sharp": (1400, 3800),
    "soft": (500, 1800), "gentle": (500, 1800), "calm": (400, 1600), "차분": (400, 1600),
}
DEFAULT_BAND = (500, 3000)


def timbre_band(keywords):
    """음색 키워드 목록에서 기대 스펙트럼 중심 대역을 평균으로 구한다."""
    bands = [TIMBRE_BANDS[k.lower()] for k in keywords if k.lower() in TIMBRE_BANDS]
    if not bands:
        return DEFAULT_BAND
    lo = sum(b[0] for b in bands) / len(bands)
    hi = sum(b[1] for b in bands) / len(bands)
    return lo, hi


# ---------------------------------------------------------------- 저장소
class StoreError(Exception):
    pass


def load_store(path):
    path = Path(path)
    if not path.exists():
        return {"version": 1, "bibles": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise StoreError(f"바이블 저장소가 손상됐습니다 ({path}): {e}")
    if not isinstance(data, dict) or "bibles" not in data:
        raise StoreError(f"바이블 저장소 형식이 올바르지 않습니다 ({path})")
    return data


def save_store(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_bible(store, name):
    bible = store["bibles"].get(name)
    if bible is None:
        raise StoreError(
            f"'{name}' 바이블이 없습니다. `seed`로 시트에서 만들거나 "
            f"`bible add {name} ...`로 등록하세요. (등록된 캐릭터: "
            f"{', '.join(sorted(store['bibles'])) or '없음'})")
    return bible


def make_bible(name, genre, bpm_min, bpm_max, timbre, vocal_range,
               motif_instrument, motif_phrase, forbidden, source="manual",
               character_class="", department=""):
    if not (BPM_ABS_MIN <= bpm_min < bpm_max <= BPM_ABS_MAX):
        raise ValueError(f"BPM 범위가 올바르지 않습니다: {bpm_min}~{bpm_max} "
                         f"({BPM_ABS_MIN}~{BPM_ABS_MAX} 안에서 min<max여야 합니다)")
    vname, vlo, vhi = parse_vocal_range(vocal_range)
    return {
        "character": name,
        "vocal": {"timbre_keywords": list(timbre), "range_name": vname,
                  "range_hz": [round(vlo, 2), round(vhi, 2)]},
        "motif": {"instrument": motif_instrument, "phrase": motif_phrase},
        "genre": genre,
        "bpm": {"min": int(bpm_min), "max": int(bpm_max)},
        "forbidden": list(forbidden),
        "reference": None,
        "source": source,
        "character_class": character_class,
        "department": department,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------- 시트 시드
DEPT_RULES = [
    ("정보탐색", {"genre": "mystery jazz pop", "instrument": "pizzicato strings & vibraphone",
                  "bpm": (95, 120), "timbre": ["clear", "crisp"], "forbidden": ["muddy mix", "off-key vocals"]}),
    ("코드", {"genre": "chiptune synthwave", "instrument": "square-wave arpeggio synth",
              "bpm": (120, 145), "timbre": ["bright", "crisp"], "forbidden": ["lo-fi noise", "off-key vocals"]}),
    ("디자인", {"genre": "dreamy orchestral pop", "instrument": "music box & strings",
                "bpm": (90, 115), "timbre": ["dreamy", "sweet"], "forbidden": ["harsh distortion", "off-key vocals"]}),
    ("기록", {"genre": "ambient piano ballad", "instrument": "solo piano",
              "bpm": (65, 85), "timbre": ["warm", "gentle"], "forbidden": ["distortion", "rap", "off-key vocals"]}),
    ("음악", {"genre": "orchestral pop", "instrument": "starlight harp",
              "bpm": (95, 120), "timbre": ["bright", "ethereal"], "forbidden": ["off-key vocals", "muddy mix"]}),
    ("운영", {"genre": "folk march", "instrument": "acoustic guitar & marching drum",
              "bpm": (100, 125), "timbre": ["warm", "strong"], "forbidden": ["off-key vocals"]}),
    ("헌터", {"genre": "dark cinematic rock", "instrument": "electric guitar riff",
              "bpm": (130, 155), "timbre": ["dark", "powerful"], "forbidden": ["cute idol pop", "off-key vocals"]}),
]

CLASS_RULES = [  # (키워드들, 덮어쓸 값) — 위에서부터 먼저 맞는 규칙 적용
    (("음유시인",), {"genre": "orchestral ballad", "instrument": "starlight harp", "bpm": (75, 95)}),
    (("운율 시인", "시인"), {"genre": "folk ballad", "instrument": "lute", "bpm": (70, 90)}),
    (("이야기꾼", "동화"), {"genre": "storybook folk", "instrument": "music box & narration", "bpm": (75, 95)}),
    (("선율 소환사", "음향술사"), {"genre": "synth pop", "instrument": "starlight keyboard synth", "bpm": (110, 135)}),
    (("선율 재생",), {"genre": "lofi music-box ambient", "instrument": "music box", "bpm": (70, 90)}),
    (("연금술사",), {"genre": "orchestral pop", "instrument": "violin & strings", "bpm": (100, 125)}),
    (("기사", "용사", "선장", "대장"), {"genre": "heroic orchestral", "instrument": "brass & choir", "bpm": (110, 135)}),
    (("헌터", "사냥꾼", "추적"), {"genre": "dark cinematic rock", "instrument": "electric guitar riff", "bpm": (130, 155)}),
    (("사서", "기록", "서기관", "보관", "아카이브"), {"genre": "ambient piano ballad", "instrument": "solo piano", "bpm": (65, 85)}),
    (("디자이너", "화가", "팔레트", "색채"), {"genre": "dreamy art pop", "instrument": "celesta & strings", "bpm": (90, 110)}),
    (("공학자", "룬 설계", "룬 연결"), {"genre": "electronic synthwave", "instrument": "modular synth arpeggio", "bpm": (120, 140)}),
    (("정찰", "전령", "탐험", "현장"), {"genre": "adventure pop", "instrument": "pizzicato strings & flute", "bpm": (120, 140)}),
    (("종지기",), {"genre": "chime ambient pop", "instrument": "glockenspiel chimes", "bpm": (85, 105)}),
    (("연출술사", "모션술사"), {"genre": "cinematic pop", "instrument": "strings & piano", "bpm": (95, 120)}),
    (("마음 연결", "소통"), {"genre": "warm acoustic pop", "instrument": "acoustic guitar & piano", "bpm": (85, 105)}),
]

PERSONALITY_RULES = [  # (키워드들, 음색 추가, BPM 이동)
    (("밝", "활발", "장난", "발랄", "신나", "에너지"), ["bright"], +8),
    (("차분", "조용", "온화", "부드럽", "정중"), ["warm"], -6),
    (("몽환", "감수성", "섬세", "상상력"), ["ethereal"], -4),
    (("냉정", "정확", "논리", "꼼꼼"), ["clear"], 0),
    (("위엄", "결단", "강렬", "책임"), ["powerful"], +4),
    (("귀여", "다정", "따뜻", "공감"), ["sweet"], -2),
    (("호기심", "실험"), ["crisp"], +4),
]


def parse_sheet_characters(sheets_dir):
    """캐릭터 시트 마크다운에서 캐릭터별 필드를 파싱한다."""
    sheets_dir = Path(sheets_dir)
    if not sheets_dir.is_dir():
        raise StoreError(f"캐릭터 시트 폴더를 찾을 수 없습니다: {sheets_dir}")
    characters = []
    for md in sorted(sheets_dir.glob("*.md")):
        text = md.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^## ", text)
        for sec in sections[1:]:
            lines = sec.splitlines()
            if not lines:
                continue
            name = re.split(r"[\s(]", lines[0].strip())[0]
            fields = {}
            for line in lines[1:]:
                m = re.match(r"^- ([^:]+):\s*(.+)$", line.strip())
                if m:
                    fields[m.group(1).strip()] = m.group(2).strip()
            if "이세계 클래스" not in fields and "소속" not in fields:
                continue  # 부서 가이드 등 캐릭터가 아닌 섹션 제외
            if not name or name.endswith("가이드"):
                continue
            characters.append({
                "name": name,
                "class": fields.get("이세계 클래스", ""),
                "department": fields.get("소속", ""),
                "race": fields.get("종족", ""),
                "personality": fields.get("성격", ""),
                "appearance": fields.get("외형", ""),
                "sheet": md.name,
            })
    return characters


def seed_bible_for(char):
    """클래스·성격·부서 키워드 매핑으로 초기 바이블을 만든다."""
    dept_text = char["department"] + char["race"]
    base = {"genre": "orchestral pop", "instrument": "starlight harp",
            "bpm": (95, 120), "timbre": ["bright"], "forbidden": ["off-key vocals"]}
    for key, rule in DEPT_RULES:
        if key in dept_text:
            base = {**base, **rule}
            break
    for keywords, override in CLASS_RULES:
        if any(k in char["class"] for k in keywords):
            base = {**base, **override}
            break
    timbre = list(base["timbre"])
    bpm_lo, bpm_hi = base["bpm"]
    for keywords, add, shift in PERSONALITY_RULES:
        if any(k in char["personality"] for k in keywords):
            for t in add:
                if t not in timbre:
                    timbre.append(t)
            bpm_lo += shift
            bpm_hi += shift
    bpm_lo = max(BPM_ABS_MIN, bpm_lo)
    bpm_hi = min(BPM_ABS_MAX, max(bpm_lo + 5, bpm_hi))
    # 음역 추정: 외형의 청년/남성 단서 -> tenor, 드워프 장인풍 -> baritone, 그 외 종족 기본값
    app = char["appearance"]
    if "청년" in app or "남성" in app or "소년" in app:
        vrange = "tenor"
    elif "드워프" in char["race"] and ("장인" in app or "수염" in app):
        vrange = "baritone"
    elif "현자" in char["race"]:
        vrange = "alto"
    else:
        vrange = "soprano"
    phrase = f"{char['class']} signature motif" if char["class"] else "signature motif"
    return make_bible(
        char["name"], base["genre"], bpm_lo, bpm_hi, timbre[:3], vrange,
        base["instrument"], phrase, base["forbidden"],
        source=f"seed:{char['sheet']}", character_class=char["class"],
        department=char["department"])


# ---------------------------------------------------------------- 오디오 분석
class AudioError(Exception):
    pass


def load_wav(path):
    """WAV를 모노 float 배열로 읽는다. WAV 외 포맷/손상 파일은 AudioError."""
    path = Path(path)
    if not path.exists():
        raise AudioError(f"오디오 파일을 찾을 수 없습니다: {path}")
    if path.suffix.lower() not in (".wav", ".wave"):
        raise AudioError(
            f"WAV 파일만 분석할 수 있습니다: {path.name} — 먼저 WAV로 변환하세요. "
            f"예) ffmpeg -i {path.name} {path.stem}.wav")
    try:
        from scipy.io import wavfile
        sr, data = wavfile.read(str(path))
    except Exception as e:
        raise AudioError(f"오디오 파일을 읽을 수 없습니다 (손상되었거나 WAV 형식이 아님): {path.name} ({e})")
    if data.size == 0:
        raise AudioError(f"오디오가 비어 있습니다: {path.name}")
    if data.ndim > 1:
        data = data.mean(axis=1)
    if np.issubdtype(data.dtype, np.integer):
        info = np.iinfo(data.dtype)
        y = data.astype(np.float64) / max(abs(info.min), info.max)
    elif data.dtype == np.uint8:
        y = (data.astype(np.float64) - 128) / 128.0
    else:
        y = data.astype(np.float64)
    y = np.nan_to_num(y)
    if len(y) < sr * 0.25:
        raise AudioError(f"오디오가 너무 짧습니다 (0.25초 미만): {path.name}")
    return y, int(sr)


def stft_mag(y, frame=2048, hop=512):
    win = np.hanning(frame)
    if len(y) < frame:
        y = np.pad(y, (0, frame - len(y)))
    n_frames = 1 + (len(y) - frame) // hop
    mags = np.empty((n_frames, frame // 2 + 1))
    for i in range(n_frames):
        seg = y[i * hop:i * hop + frame] * win
        mags[i] = np.abs(np.fft.rfft(seg))
    return mags


def spectral_centroid_hz(mags, sr, frame=2048):
    freqs = np.fft.rfftfreq(frame, 1.0 / sr)
    total = mags.sum(axis=1)
    total[total == 0] = 1.0
    centroids = (mags * freqs).sum(axis=1) / total
    energy = total
    return float(np.average(centroids, weights=energy)) if energy.sum() > 0 else 0.0


def onset_envelope(mags):
    """스펙트럼 플럭스 기반 온셋 엔벨로프."""
    diff = np.diff(mags, axis=0)
    flux = np.maximum(diff, 0).sum(axis=1)
    flux = np.concatenate([[0.0], flux])
    peak = flux.max()
    return flux / peak if peak > 0 else flux


def estimate_tempo_bpm(env, fps, bpm_lo=40, bpm_hi=200):
    """온셋 엔벨로프 자기상관 + 고조파 합산으로 템포(BPM)를 추정한다. 실패 시 None.

    단순 자기상관 최대값은 진짜 주기가 소수 프레임일 때 상관이 인접 칸으로
    갈라져 2배 주기(절반 템포)에 지는 옥타브 오류를 낸다. 후보 주기마다
    ac[lag] + ac[2lag]/2 + ac[3lag]/3 + ac[4lag]/4 를 합산하면 진짜 주기가
    자기 고조파들의 지지를 받아 2배 주기를 이긴다.
    """
    if env is None or len(env) < fps or env.max() <= 0:
        return None
    env = env - env.mean()
    n = len(env)
    fft = np.fft.rfft(env, n=2 * n)
    ac = np.fft.irfft(fft * np.conj(fft))[:n]
    if ac[0] <= 0:
        return None
    lag_min = max(1.0, fps * 60 / bpm_hi)
    lag_max = min(float(n - 1), fps * 60 / bpm_lo)
    if lag_max <= lag_min:
        return None

    def ac_at(x):
        if x >= n - 1:
            return 0.0
        i = int(x)
        frac = x - i
        return float(ac[i] * (1 - frac) + ac[i + 1] * frac)

    def harmonic_score(lag):
        return sum(ac_at(k * lag) / k for k in (1, 2, 3, 4) if k * lag < n - 1)

    step = 0.1
    candidates = np.arange(lag_min, lag_max + step, step)
    scores = np.array([harmonic_score(l) for l in candidates])
    best = int(np.argmax(scores))
    if scores[best] <= 0:
        return None
    lag = float(candidates[best])
    # 포물선 보간으로 피크 위치 정밀화
    if 0 < best < len(scores) - 1:
        a, b, c = scores[best - 1], scores[best], scores[best + 1]
        denom = a - 2 * b + c
        shift = float(np.clip(0.5 * (a - c) / denom, -1, 1)) if denom != 0 else 0.0
        lag += shift * step
    period_sec = lag / fps
    return 60.0 / period_sec if period_sec > 0 else None


def mel_filterbank(sr, n_fft=2048, n_filters=26, fmin=20.0, fmax=None):
    fmax = fmax or sr / 2
    def hz_to_mel(f):
        return 2595 * np.log10(1 + f / 700)
    def mel_to_hz(m):
        return 700 * (10 ** (m / 2595) - 1)
    points = mel_to_hz(np.linspace(hz_to_mel(fmin), hz_to_mel(fmax), n_filters + 2))
    bins = np.floor((n_fft + 1) * points / sr).astype(int)
    fb = np.zeros((n_filters, n_fft // 2 + 1))
    for i in range(n_filters):
        lo, mid, hi = bins[i], bins[i + 1], bins[i + 2]
        for j in range(lo, mid):
            if mid > lo:
                fb[i, j] = (j - lo) / (mid - lo)
        for j in range(mid, hi):
            if hi > mid:
                fb[i, j] = (hi - j) / (hi - mid)
    return fb


def mfcc_like(mags, sr, n_coeff=13):
    """멜 필터뱅크 + 로그 + DCT-II 간이 MFCC. 프레임 평균 벡터를 반환한다."""
    power = mags ** 2
    fb = mel_filterbank(sr)
    mel_energy = power @ fb.T
    log_mel = np.log(mel_energy + 1e-10)
    # DCT-II (직교 정규화) 직접 구현
    n_filt = log_mel.shape[1]
    k = np.arange(n_coeff)[:, None]
    n_idx = np.arange(n_filt)[None, :]
    dct_mat = np.cos(np.pi * k * (2 * n_idx + 1) / (2 * n_filt))
    dct_mat[0] *= 1 / math.sqrt(2)
    dct_mat *= math.sqrt(2 / n_filt)
    coeffs = log_mel @ dct_mat.T
    return coeffs.mean(axis=0)


def estimate_pitch_hz(y, sr, frame=2048, hop=1024, fmin=50.0, fmax=1200.0):
    """자기상관 기반 프레임 피치 추정 후 중앙값을 반환한다. 실패 시 None."""
    lag_min, lag_max = int(sr / fmax), int(sr / fmin)
    pitches = []
    rms_all = np.sqrt(np.mean(y ** 2)) if len(y) else 0
    if rms_all <= 0:
        return None
    for start in range(0, max(1, len(y) - frame), hop):
        seg = y[start:start + frame]
        if len(seg) < frame:
            break
        rms = np.sqrt(np.mean(seg ** 2))
        if rms < 0.25 * rms_all:
            continue
        seg = seg - seg.mean()
        ac = np.correlate(seg, seg, mode="full")[frame - 1:]
        if ac[0] <= 0:
            continue
        ac = ac / ac[0]
        window = ac[lag_min:lag_max + 1]
        if len(window) == 0:
            continue
        lag = lag_min + int(np.argmax(window))
        if ac[lag] < 0.35:  # 주기성이 약하면 무성 프레임으로 제외
            continue
        if 0 < lag < len(ac) - 1:
            a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
            denom = a - 2 * b + c
            shift = float(np.clip(0.5 * (a - c) / denom, -1, 1)) if denom != 0 else 0.0
        else:
            shift = 0.0
        pitches.append(sr / (lag + shift))
    return float(np.median(pitches)) if pitches else None


def analyze_audio(path):
    """오디오 파일에서 바이블 대조용 특징을 추출한다."""
    try:
        import librosa  # noqa: F401
        backend = "librosa"
    except ImportError:
        backend = "numpy/scipy"
    y, sr = load_wav(path)
    if backend == "librosa":
        feats = _analyze_librosa(y, sr)
    else:
        feats = _analyze_numpy(y, sr)
    feats["backend"] = backend
    feats["duration_sec"] = round(len(y) / sr, 3)
    feats["sample_rate"] = sr
    feats["file"] = str(path)
    return feats


def _analyze_numpy(y, sr):
    frame, hop = 2048, 512
    mags = stft_mag(y, frame, hop)
    centroid = spectral_centroid_hz(mags, sr, frame)
    env = onset_envelope(mags)
    tempo = estimate_tempo_bpm(env, sr / hop)
    mfcc = mfcc_like(mags, sr)
    pitch = estimate_pitch_hz(y, sr)
    zcr = float(np.mean(np.abs(np.diff(np.signbit(y)))))
    rms = float(np.sqrt(np.mean(y ** 2)))
    return {
        "tempo_bpm": round(tempo, 2) if tempo else None,
        "spectral_centroid_hz": round(centroid, 2),
        "mfcc_mean": [round(float(v), 4) for v in mfcc],
        "pitch_median_hz": round(pitch, 2) if pitch else None,
        "zero_crossing_rate": round(zcr, 5),
        "rms": round(rms, 5),
    }


def _analyze_librosa(y, sr):
    import librosa
    tempo_arr, _ = librosa.beat.beat_track(y=y, sr=sr)
    tempo = float(np.atleast_1d(tempo_arr)[0])
    centroid = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13).mean(axis=1)
    f0 = librosa.yin(y, fmin=50, fmax=1200, sr=sr)
    pitch = float(np.median(f0)) if len(f0) else None
    zcr = float(np.mean(librosa.feature.zero_crossing_rate(y)))
    return {
        "tempo_bpm": round(tempo, 2) if tempo else None,
        "spectral_centroid_hz": round(centroid, 2),
        "mfcc_mean": [round(float(v), 4) for v in mfcc],
        "pitch_median_hz": round(pitch, 2) if pitch else None,
        "zero_crossing_rate": round(zcr, 5),
        "rms": round(float(np.sqrt(np.mean(y ** 2))), 5),
    }


# ---------------------------------------------------------------- 바이블 대조
def _tokens(text):
    return [t for t in re.split(r"[^0-9a-zA-Z가-힣]+", (text or "").lower()) if t]


def compare(bible, feats, metadata_text=""):
    """분석 특징과 바이블을 대조해 점수·이탈·수정 프롬프트를 만든다."""
    deviations, notes = [], []
    meta = (metadata_text or "").lower()
    meta_tokens = set(_tokens(meta))

    # --- BPM (30점)
    bpm_lo, bpm_hi = bible["bpm"]["min"], bible["bpm"]["max"]
    tempo = feats.get("tempo_bpm")
    if tempo is None:
        bpm_score = 10.0
        deviations.append("템포를 추정하지 못했습니다 (박자가 약하거나 무음 구간이 많음)")
    elif bpm_lo <= tempo <= bpm_hi:
        bpm_score = 30.0
    else:
        dist = bpm_lo - tempo if tempo < bpm_lo else tempo - bpm_hi
        bpm_score = max(0.0, 30.0 - dist * 0.6)
        direction = "느림" if tempo < bpm_lo else "빠름"
        deviations.append(f"BPM 이탈: 추정 {tempo:.1f} BPM — 바이블 범위 {bpm_lo}~{bpm_hi}보다 {dist:.1f} BPM {direction}")

    # --- 음색 (25점): 스펙트럼 중심 대역 + (있으면) 기준 MFCC 거리
    centroid = feats.get("spectral_centroid_hz") or 0.0
    band_lo, band_hi = timbre_band(bible["vocal"]["timbre_keywords"])
    if band_lo <= centroid <= band_hi:
        centroid_score = 25.0
    else:
        bound = band_lo if centroid < band_lo else band_hi
        octaves = abs(math.log2(max(centroid, 1.0) / bound))
        centroid_score = max(0.0, 25.0 - octaves * 16.0)
        side = "어둡고 무거움" if centroid < band_lo else "날카롭고 가벼움"
        deviations.append(
            f"음색 이탈: 스펙트럼 중심 {centroid:.0f}Hz — 기대 대역 {band_lo:.0f}~{band_hi:.0f}Hz보다 {side} "
            f"(음색 키워드: {', '.join(bible['vocal']['timbre_keywords']) or '기본'})")
    timbre_score = centroid_score
    ref = bible.get("reference")
    mfcc_dist = None
    if ref and ref.get("mfcc_mean") and feats.get("mfcc_mean"):
        a = np.array(feats["mfcc_mean"][1:13], dtype=float)
        b = np.array(ref["mfcc_mean"][1:13], dtype=float)
        mfcc_dist = float(np.linalg.norm(a - b))
        mfcc_score = 25.0 * math.exp(-mfcc_dist / 10.0)
        timbre_score = 0.5 * centroid_score + 0.5 * mfcc_score
        if mfcc_dist > 12:
            deviations.append(f"음색 거리 큼: 기준곡 MFCC 거리 {mfcc_dist:.1f} (기준곡과 음색이 다름)")

    # --- 음역 (15점)
    pitch = feats.get("pitch_median_hz")
    vlo, vhi = bible["vocal"]["range_hz"]
    if pitch is None:
        pitch_score = 7.0
        notes.append("피치를 추정하지 못해 음역 점수는 중립 처리")
    elif vlo <= pitch <= vhi:
        pitch_score = 15.0
    else:
        bound = vlo if pitch < vlo else vhi
        semis = abs(12 * math.log2(pitch / bound))
        pitch_score = max(0.0, 15.0 - semis * 1.2)
        deviations.append(
            f"음역 이탈: 추정 피치 중앙값 {pitch:.0f}Hz — 바이블 음역 "
            f"{bible['vocal']['range_name']}({vlo:.0f}~{vhi:.0f}Hz) 밖 ({semis:.1f}반음)")

    # --- 모티프 (15점) / 장르 (15점): 메타데이터 기반
    motif = bible["motif"]
    motif_tokens = set(_tokens(motif["instrument"])) | set(_tokens(motif["phrase"]))
    genre_tokens = set(_tokens(bible["genre"]))
    if not meta.strip():
        motif_score, genre_score = 8.0, 8.0
        notes.append("메타데이터(--tags/--prompt)가 없어 모티프·장르는 중립 처리")
    else:
        inst_tokens = set(_tokens(motif["instrument"]))
        if inst_tokens & meta_tokens:
            motif_score = 15.0
        elif motif_tokens & meta_tokens:
            motif_score = 10.0
            deviations.append(f"모티프 약함: 핵심 악기 '{motif['instrument']}'가 메타데이터에 없음")
        else:
            motif_score = 3.0
            deviations.append(f"모티프 누락: '{motif['instrument']}' / '{motif['phrase']}'가 메타데이터에 없음")
        if genre_tokens and genre_tokens <= meta_tokens:
            genre_score = 15.0
        elif genre_tokens & meta_tokens:
            genre_score = 10.0
            deviations.append(f"장르 부분 일치: 바이블 장르 '{bible['genre']}' 중 일부만 메타데이터에 있음")
        else:
            genre_score = 4.0
            deviations.append(f"장르 불일치: 바이블 장르 '{bible['genre']}'가 메타데이터에 없음")

    # --- 금지 요소 (감점)
    forbidden_hits = []
    for f in bible["forbidden"]:
        ftoks = set(_tokens(f))
        if f.lower() in meta or (ftoks and ftoks <= meta_tokens):
            forbidden_hits.append(f)
    penalty = 12.0 * len(forbidden_hits)
    for f in forbidden_hits:
        deviations.append(f"금지 요소 탐지: '{f}'가 메타데이터에 포함됨 (-12점)")

    total = bpm_score + timbre_score + pitch_score + motif_score + genre_score - penalty
    total = float(np.clip(total, 0, 100))

    fix_prompt = build_fix_prompt(bible, feats, deviations, forbidden_hits)
    return {
        "character": bible["character"],
        "score": round(total, 1),
        "subscores": {
            "bpm": round(bpm_score, 1), "timbre": round(timbre_score, 1),
            "pitch_range": round(pitch_score, 1), "motif": round(motif_score, 1),
            "genre": round(genre_score, 1), "forbidden_penalty": round(-penalty, 1),
        },
        "deviations": deviations,
        "notes": notes,
        "forbidden_hits": forbidden_hits,
        "mfcc_distance": round(mfcc_dist, 3) if mfcc_dist is not None else None,
        "features": feats,
        "fix_prompt": fix_prompt,
        "verdict": ("일치" if total >= 75 else "부분 일치" if total >= 50 else "불일치"),
    }


def build_fix_prompt(bible, feats, deviations, forbidden_hits):
    """바이블과 이탈 지점을 바탕으로 Suno 수정 프롬프트를 만든다."""
    mid_bpm = (bible["bpm"]["min"] + bible["bpm"]["max"]) // 2
    timbre = ", ".join(bible["vocal"]["timbre_keywords"]) or "clear"
    tags = [
        f"{timbre} {bible['vocal']['range_name']} vocal",
        f"{bible['motif']['instrument']} motif",
        bible["motif"]["phrase"],
        bible["genre"],
        f"{mid_bpm} BPM",
    ]
    corrections = []
    tempo = feats.get("tempo_bpm")
    if tempo is not None and tempo > bible["bpm"]["max"]:
        corrections.append(f"slow the tempo down to {mid_bpm} BPM")
    elif tempo is not None and tempo < bible["bpm"]["min"]:
        corrections.append(f"raise the tempo to {mid_bpm} BPM")
    centroid = feats.get("spectral_centroid_hz") or 0
    band_lo, band_hi = timbre_band(bible["vocal"]["timbre_keywords"])
    if centroid and centroid < band_lo:
        corrections.append("brighter, airier tone with sparkling high frequencies")
    elif centroid and centroid > band_hi:
        corrections.append("warmer, rounder tone with softer highs")
    pitch = feats.get("pitch_median_hz")
    vlo, vhi = bible["vocal"]["range_hz"]
    if pitch and pitch < vlo:
        corrections.append(f"higher {bible['vocal']['range_name']} vocal line")
    elif pitch and pitch > vhi:
        corrections.append(f"lower {bible['vocal']['range_name']} vocal line")
    if forbidden_hits:
        corrections.append("remove " + ", ".join(forbidden_hits))
    avoid = ", ".join(bible["forbidden"]) if bible["forbidden"] else "off-key vocals"
    style = ", ".join(tags + corrections)
    sentence = (f"{bible['character']}의 테마송으로 다시 생성해줘: {timbre}한 "
                f"{bible['vocal']['range_name']} 보컬에 {bible['motif']['instrument']} 모티프"
                f"({bible['motif']['phrase']})를 얹은 {bible['genre']} 곡, {mid_bpm} BPM. "
                f"금지 요소({avoid})는 넣지 말 것.")
    return {"suno_style_tags": style, "sentence": sentence, "avoid": avoid,
            "corrections": corrections}


# ---------------------------------------------------------------- CLI 명령
def split_csv(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def cmd_bible_add(store_path, args):
    store = load_store(store_path)
    name = args.name.strip()
    if not name:
        print("오류: 캐릭터 이름이 비어 있습니다.", file=sys.stderr)
        return 2
    if name in store["bibles"] and not args.overwrite:
        print(f"오류: '{name}' 바이블이 이미 있습니다. 덮어쓰려면 --overwrite를 쓰세요.", file=sys.stderr)
        return 2
    try:
        bible = make_bible(name, args.genre, args.bpm_min, args.bpm_max,
                           split_csv(args.timbre), args.vocal_range,
                           args.motif_instrument, args.motif_phrase,
                           split_csv(args.forbidden))
    except ValueError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    old_ref = store["bibles"].get(name, {}).get("reference")
    if old_ref:
        bible["reference"] = old_ref
    store["bibles"][name] = bible
    save_store(store_path, store)
    if args.json:
        print(json.dumps(bible, ensure_ascii=False, indent=2))
    else:
        print(f"바이블 등록 완료: {name} ({bible['genre']}, {bible['bpm']['min']}~{bible['bpm']['max']} BPM, "
              f"음역 {bible['vocal']['range_name']})")
    return 0


def print_bible(b):
    print(f"■ {b['character']} 사운드 바이블")
    print(f"  장르: {b['genre']}")
    print(f"  BPM 범위: {b['bpm']['min']}~{b['bpm']['max']}")
    print(f"  보컬 음색: {', '.join(b['vocal']['timbre_keywords']) or '-'}")
    print(f"  음역: {b['vocal']['range_name']} ({b['vocal']['range_hz'][0]:.0f}~{b['vocal']['range_hz'][1]:.0f}Hz)")
    print(f"  모티프 악기: {b['motif']['instrument']}")
    print(f"  모티프 프레이즈: {b['motif']['phrase']}")
    print(f"  금지 요소: {', '.join(b['forbidden']) or '-'}")
    ref = b.get("reference")
    print(f"  기준곡: {ref['file'] if ref else '(없음 — bible set-ref로 등록)'}")
    if b.get("character_class"):
        print(f"  클래스: {b['character_class']} / 소속: {b.get('department', '-')}")
    print(f"  출처: {b.get('source', '-')} / 갱신: {b.get('updated_at', '-')}")


def cmd_bible_show(store_path, args):
    store = load_store(store_path)
    bible = get_bible(store, args.name)
    if args.json:
        print(json.dumps(bible, ensure_ascii=False, indent=2))
    else:
        print_bible(bible)
    return 0


def cmd_bible_list(store_path, args):
    store = load_store(store_path)
    if args.json:
        print(json.dumps(sorted(store["bibles"].keys()), ensure_ascii=False, indent=2))
        return 0
    if not store["bibles"]:
        print("등록된 바이블이 없습니다. `seed` 또는 `bible add`로 등록하세요.")
        return 0
    for name in sorted(store["bibles"]):
        b = store["bibles"][name]
        print(f"  {name:<8} {b['genre']:<28} {b['bpm']['min']}~{b['bpm']['max']} BPM  {b['motif']['instrument']}")
    print(f"총 {len(store['bibles'])}명")
    return 0


def cmd_bible_delete(store_path, args):
    store = load_store(store_path)
    get_bible(store, args.name)
    del store["bibles"][args.name]
    save_store(store_path, store)
    print(f"삭제 완료: {args.name} 바이블")
    return 0


def cmd_bible_set_ref(store_path, args):
    store = load_store(store_path)
    bible = get_bible(store, args.name)
    feats = analyze_audio(args.audio)
    bible["reference"] = {"file": str(args.audio), "mfcc_mean": feats["mfcc_mean"],
                          "spectral_centroid_hz": feats["spectral_centroid_hz"],
                          "tempo_bpm": feats["tempo_bpm"]}
    bible["updated_at"] = datetime.now().isoformat(timespec="seconds")
    save_store(store_path, store)
    print(f"기준곡 등록 완료: {args.name} <- {args.audio} "
          f"(템포 {feats['tempo_bpm']} BPM, 스펙트럼 중심 {feats['spectral_centroid_hz']:.0f}Hz)")
    return 0


def cmd_seed(store_path, args):
    store = load_store(store_path)
    characters = parse_sheet_characters(args.dir)
    created, skipped = [], []
    for char in characters:
        if char["name"] in store["bibles"] and not args.overwrite:
            skipped.append(char["name"])
            continue
        store["bibles"][char["name"]] = seed_bible_for(char)
        created.append(char["name"])
    save_store(store_path, store)
    if args.json:
        print(json.dumps({"created": created, "skipped": skipped,
                          "total_characters": len(characters)}, ensure_ascii=False, indent=2))
    else:
        print(f"시드 완료: 캐릭터 시트 {len(characters)}명 파싱 -> 바이블 {len(created)}개 생성, "
              f"{len(skipped)}개 건너뜀 (기존 유지)")
        for name in created[:10]:
            b = store["bibles"][name]
            print(f"  {name}: {b['genre']}, {b['bpm']['min']}~{b['bpm']['max']} BPM, {b['motif']['instrument']}")
        if len(created) > 10:
            print(f"  ... 외 {len(created) - 10}명")
    return 0


def cmd_analyze(store_path, args):
    feats = analyze_audio(args.audio)
    if args.json:
        print(json.dumps(feats, ensure_ascii=False, indent=2))
    else:
        print(f"분석: {args.audio} ({feats['duration_sec']}초, {feats['sample_rate']}Hz, 백엔드 {feats['backend']})")
        print(f"  템포 추정: {feats['tempo_bpm']} BPM")
        print(f"  스펙트럼 중심: {feats['spectral_centroid_hz']:.0f}Hz")
        print(f"  피치 중앙값: {feats['pitch_median_hz']}Hz")
        print(f"  MFCC 평균(13): {[round(v, 2) for v in feats['mfcc_mean']]}")
        print(f"  ZCR: {feats['zero_crossing_rate']} / RMS: {feats['rms']}")
    return 0


def cmd_check(store_path, args):
    store = load_store(store_path)
    bible = get_bible(store, args.name)
    feats = analyze_audio(args.audio)
    meta_parts = [args.tags or "", args.prompt or "", Path(args.audio).stem.replace("_", " ")]
    if args.meta:
        mp = Path(args.meta)
        if not mp.exists():
            print(f"오류: 메타데이터 파일을 찾을 수 없습니다: {mp}", file=sys.stderr)
            return 2
        try:
            meta_obj = json.loads(mp.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"오류: 메타데이터 JSON이 손상됐습니다: {e}", file=sys.stderr)
            return 2
        meta_parts.append(json.dumps(meta_obj, ensure_ascii=False))
    result = compare(bible, feats, " ".join(meta_parts))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    print(f"■ {result['character']} 바이블 대조 — {args.audio}")
    print(f"  일치 점수: {result['score']}/100 ({result['verdict']})")
    s = result["subscores"]
    print(f"  세부: BPM {s['bpm']}/30 · 음색 {s['timbre']}/25 · 음역 {s['pitch_range']}/15 · "
          f"모티프 {s['motif']}/15 · 장르 {s['genre']}/15 · 금지 감점 {s['forbidden_penalty']}")
    print(f"  분석: 템포 {feats['tempo_bpm']} BPM · 스펙트럼 중심 {feats['spectral_centroid_hz']:.0f}Hz · "
          f"피치 {feats['pitch_median_hz']}Hz")
    if result["deviations"]:
        print("  이탈 지점:")
        for d in result["deviations"]:
            print(f"    - {d}")
    else:
        print("  이탈 지점: 없음")
    for n in result["notes"]:
        print(f"  참고: {n}")
    print("  수정 프롬프트 (Suno 스타일 태그):")
    print(f"    {result['fix_prompt']['suno_style_tags']}")
    print(f"  수정 프롬프트 (문장): {result['fix_prompt']['sentence']}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="캐릭터 테마송 아이덴티티 매니저 (사운드 바이블 + 오디오 대조)")
    p.add_argument("--store", default=str(DEFAULT_STORE), help=f"바이블 JSON 저장소 (기본: {DEFAULT_STORE})")
    sub = p.add_subparsers(dest="cmd", required=True)

    bible_p = sub.add_parser("bible", help="사운드 바이블 관리")
    bsub = bible_p.add_subparsers(dest="bible_cmd", required=True)
    ba = bsub.add_parser("add", help="바이블 등록")
    ba.add_argument("name", help="캐릭터 이름")
    ba.add_argument("--genre", default="orchestral pop", help="장르 (기본: orchestral pop)")
    ba.add_argument("--bpm-min", type=int, default=90, help="BPM 하한 (기본: 90)")
    ba.add_argument("--bpm-max", type=int, default=120, help="BPM 상한 (기본: 120)")
    ba.add_argument("--timbre", default="bright", help="음색 키워드 (쉼표 구분)")
    ba.add_argument("--vocal-range", default="soprano", help="음역: soprano/alto/tenor/bass 또는 C4-C6")
    ba.add_argument("--motif-instrument", default="starlight harp", help="모티프 핵심 악기")
    ba.add_argument("--motif-phrase", default="signature motif", help="모티프 프레이즈 설명")
    ba.add_argument("--forbidden", default="off-key vocals", help="금지 요소 (쉼표 구분)")
    ba.add_argument("--overwrite", action="store_true", help="기존 바이블 덮어쓰기")
    ba.add_argument("--json", action="store_true")
    bs = bsub.add_parser("show", help="바이블 조회")
    bs.add_argument("name")
    bs.add_argument("--json", action="store_true")
    bl = bsub.add_parser("list", help="바이블 목록")
    bl.add_argument("--json", action="store_true")
    bd = bsub.add_parser("delete", help="바이블 삭제")
    bd.add_argument("name")
    br = bsub.add_parser("set-ref", help="기준곡 음색(MFCC) 등록")
    br.add_argument("name")
    br.add_argument("audio", help="기준 WAV 파일")

    sd = sub.add_parser("seed", help="캐릭터 시트에서 초기 바이블 자동 생성")
    sd.add_argument("--dir", default=str(DEFAULT_SHEETS), help=f"캐릭터 시트 폴더 (기본: {DEFAULT_SHEETS})")
    sd.add_argument("--overwrite", action="store_true", help="기존 바이블도 다시 생성")
    sd.add_argument("--json", action="store_true")

    an = sub.add_parser("analyze", help="WAV 오디오 특징 분석")
    an.add_argument("audio")
    an.add_argument("--json", action="store_true")

    ck = sub.add_parser("check", help="곡과 바이블 대조 (점수·이탈·수정 프롬프트)")
    ck.add_argument("name", help="캐릭터 이름")
    ck.add_argument("audio", help="검사할 WAV 파일")
    ck.add_argument("--tags", default="", help="곡 태그/메타데이터 텍스트 (모티프·장르·금지 대조용)")
    ck.add_argument("--prompt", default="", help="곡 제작 프롬프트 텍스트")
    ck.add_argument("--meta", default=None, help="메타데이터 JSON 파일 경로")
    ck.add_argument("--json", action="store_true")

    args = p.parse_args(argv)
    try:
        if args.cmd == "bible":
            dispatch = {"add": cmd_bible_add, "show": cmd_bible_show, "list": cmd_bible_list,
                        "delete": cmd_bible_delete, "set-ref": cmd_bible_set_ref}
            return dispatch[args.bible_cmd](args.store, args)
        dispatch = {"seed": cmd_seed, "analyze": cmd_analyze, "check": cmd_check}
        return dispatch[args.cmd](args.store, args)
    except StoreError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    except AudioError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
