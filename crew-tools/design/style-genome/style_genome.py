#!/usr/bin/env python3
"""style_genome.py — 스타일 게놈 랩 (Style Genome Lab)

이미지 집합에서 스타일을 수치화한 "스타일 게놈" JSON을 만들고,
새 자산의 스타일 드리프트를 측정하며, 색보정 LUT 이식으로 자산을
게놈 쪽으로 보정한다. 표정 12종 매트릭스의 빈칸과 생성 프롬프트도 발급한다.

사용법:
  python3 style_genome.py build <이미지들...> -o genome.json [--k 8]
  python3 style_genome.py drift genome.json <이미지> [--json]
  python3 style_genome.py transplant genome.json <이미지> -o out.webp [--json]
  python3 style_genome.py expressions <캐릭터stem> [-o out.json] [--md]
  python3 style_genome.py expressions --all [-o matrix.json]

종료 코드: 0 정상 / 2 입력 오류(빈 입력·유효 파일 없음·게놈 오류) / 3 이미지 처리 오류
의존성: PIL, numpy 만 사용한다.
"""
import argparse
import colorsys
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image

GENOME_VERSION = "1.0"
SCHEMA = "style-genome"
HERE = Path(__file__).resolve().parent
IMG_DIR = Path.home() / "workspace" / "party" / "characters" / "images"
CHAR_DIR = Path.home() / "workspace" / "party" / "characters"

# ---------------------------------------------------------------- 표정 매트릭스
# 기존 모델 시트 표정 4종(결의/미소/놀람/진지함)을 보유로 두고 12종으로 확장한다.
EXPRESSIONS_12 = [
    {"id": "determination", "ko": "결의", "existing": True,
     "en": "determined expression, firm gaze, slightly furrowed brows, confident closed-mouth resolve"},
    {"id": "gentle_smile", "ko": "미소", "existing": True,
     "en": "gentle warm smile, soft relaxed eyes, calm friendly expression"},
    {"id": "surprised", "ko": "놀람", "existing": True,
     "en": "surprised expression, wide eyes, raised eyebrows, small open mouth"},
    {"id": "serious", "ko": "진지함", "existing": True,
     "en": "serious focused expression, steady gaze, neutral mouth, composed intensity"},
    {"id": "joy", "ko": "기쁨", "existing": False,
     "en": "joyful laughing expression, bright open smile, sparkling happy eyes, raised cheeks"},
    {"id": "sadness", "ko": "슬픔", "existing": False,
     "en": "sad expression, downturned eyebrows, glistening teary eyes, trembling lips"},
    {"id": "anger", "ko": "분노", "existing": False,
     "en": "angry expression, sharply furrowed brows, glaring eyes, clenched teeth"},
    {"id": "flustered", "ko": "당황", "existing": False,
     "en": "flustered panicked expression, wavy mouth, sweat drop, darting eyes, hands raised defensively"},
    {"id": "sleepy", "ko": "졸림", "existing": False,
     "en": "sleepy drowsy expression, half-closed eyes, small yawn, drooping head tilt"},
    {"id": "confident", "ko": "자신감", "existing": False,
     "en": "confident smirk, chin slightly raised, one eyebrow raised, self-assured grin"},
    {"id": "shy", "ko": "부끄러움", "existing": False,
     "en": "shy embarrassed expression, blushing cheeks, averted gaze, fidgeting fingers"},
    {"id": "focused", "ko": "집중", "existing": False,
     "en": "deeply focused expression, narrowed analytical eyes, slight head tilt, lips pressed in concentration"},
]

# stem -> 한국어 이름 (캐릭터 시트 제목에서 확인된 것만; 없으면 stem 그대로 사용)
STEM_KO = {
    "bibi": "비비", "luna": "루나", "haneul": "하늘", "minseo": "민서", "jimin": "지민",
    "ruan": "루안", "luca": "루카", "theo": "테오", "gaon": "가온", "miro": "미로",
    "danwoo": "단우", "lira": "리라", "sora": "소라", "haeon": "해온", "kael": "카엘",
    "sera": "세라", "vain": "바인",
}


def expression_prompt(stem, expr):
    ko = STEM_KO.get(stem, stem)
    return (
        f"Expression sheet bust portrait of the exact same character as in "
        f"{stem}-model-sheet.webp (character '{ko}'): identical face, hair color and hairstyle, "
        f"identical outfit and accessories, do not redesign. Expression: {expr['en']}. "
        f"Japanese isekai anime style, vivid colors with blue and gold starlight accents, "
        f"clean white background, front view, consistent line art, palette and color temperature "
        f"with the reference model sheet."
    )


# ---------------------------------------------------------------- 색 공간 유틸
def rgb_to_hsv_arr(rgb):
    """rgb: (...,3) float 0..255 -> hsv (h 0..360, s 0..1, v 0..1)"""
    rgb = rgb / 255.0
    mx = rgb.max(axis=-1)
    mn = rgb.min(axis=-1)
    diff = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    safe_diff = np.where(diff > 1e-9, diff, 1.0)
    h = np.where(mx == r, (60 * ((g - b) / safe_diff) + 360) % 360,
                 np.where(mx == g, 60 * ((b - r) / safe_diff) + 120,
                          60 * ((r - g) / safe_diff) + 240))
    h = np.where(diff > 1e-9, h, 0.0)
    s = np.where(mx > 1e-9, diff / np.maximum(mx, 1e-9), 0.0)
    return np.stack([h, s, mx], axis=-1)


def hsv_to_rgb_arr(hsv):
    h = (hsv[..., 0] % 360) / 60.0
    s, v = hsv[..., 1], hsv[..., 2]
    c = v * s
    x = c * (1 - np.abs(h % 2 - 1))
    m = v - c
    z = np.zeros_like(c)
    rgb = np.zeros(hsv.shape)
    conds = [(h < 1, (c, x, z)), (h < 2, (x, c, z)), (h < 3, (z, c, x)),
             (h < 4, (z, x, c)), (h < 5, (x, z, c)), (h >= 5, (c, z, x))]
    for cond, chans in conds:
        for i, ch in enumerate(chans):
            rgb[..., i] = np.where(cond, ch + m, rgb[..., i])
    return (rgb * 255).clip(0, 255)


def foreground_mask(arr_rgb, arr_alpha=None):
    """흰 배경/투명을 제외한 전경 마스크. 모델 시트의 흰 배경이 팔레트를 지배하지 않게 한다."""
    if arr_alpha is not None and arr_alpha.min() < 250:
        return arr_alpha > 40
    mx = arr_rgb.max(axis=-1)
    mn = arr_rgb.min(axis=-1)
    near_white = (mn > 238) & ((mx - mn) < 18)
    return ~near_white


def load_image_rgb(path, max_side=384):
    """이미지를 열고 (rgb float 배열, alpha 배열|None, 원본 크기)를 반환. 실패 시 예외."""
    with Image.open(path) as im:
        im.load()
        orig_size = im.size
        alpha = None
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            alpha = np.asarray(rgba)[..., 3].astype(np.float64)
            rgb_im = rgba.convert("RGB")
        else:
            rgb_im = im.convert("RGB")
        if max(rgb_im.size) > max_side:
            scale = max_side / max(rgb_im.size)
            new = (max(1, int(rgb_im.size[0] * scale)), max(1, int(rgb_im.size[1] * scale)))
            rgb_im = rgb_im.resize(new, Image.LANCZOS)
            if alpha is not None:
                alpha = np.asarray(Image.fromarray(alpha.astype(np.uint8)).resize(new, Image.LANCZOS)).astype(np.float64)
        arr = np.asarray(rgb_im).astype(np.float64)
    return arr, alpha, orig_size


# ---------------------------------------------------------------- 특징 추출
def kmeans_palette(pixels, k=6, seed=42, iters=40):
    """pixels: (N,3) float. 결정적 k-means. 반환: [{rgb:[r,g,b], hex, weight}]"""
    if len(pixels) == 0:
        return []
    k = min(k, len(pixels))
    rng = np.random.default_rng(seed)
    # k-means++ 스타일 초기화
    centers = [pixels[rng.integers(len(pixels))]]
    for _ in range(1, k):
        d2 = np.min([((pixels - c) ** 2).sum(axis=1) for c in centers], axis=0)
        probs = d2 / d2.sum() if d2.sum() > 0 else None
        centers.append(pixels[rng.choice(len(pixels), p=probs)])
    centers = np.array(centers, dtype=np.float64)
    labels = np.zeros(len(pixels), dtype=int)
    for _ in range(iters):
        dists = ((pixels[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new_labels = dists.argmin(axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for j in range(k):
            members = pixels[labels == j]
            if len(members):
                centers[j] = members.mean(axis=0)
    palette = []
    for j in range(k):
        w = float((labels == j).mean())
        rgb = [int(round(v)) for v in centers[j]]
        palette.append({"rgb": rgb, "hex": "#%02X%02X%02X" % tuple(rgb), "weight": round(w, 4)})
    palette.sort(key=lambda p: -p["weight"])
    return palette


def extract_features(path, palette_k=6):
    arr, alpha, orig_size = load_image_rgb(path)
    feat = extract_features_from_array(arr, alpha, palette_k=palette_k)
    feat["file"] = str(path)
    feat["size"] = list(orig_size)
    return feat


def extract_features_from_array(arr, alpha=None, palette_k=6):
    mask = foreground_mask(arr, alpha)
    fg = arr[mask]
    if len(fg) < 100:  # 전경이 거의 없으면 전체 사용
        fg = arr.reshape(-1, 3)
        mask = np.ones(arr.shape[:2], dtype=bool)
    rng = np.random.default_rng(123)
    sample = fg[rng.choice(len(fg), size=min(9000, len(fg)), replace=False)] if len(fg) > 9000 else fg

    mean_rgb = fg.mean(axis=0)
    warmth = float((mean_rgb[0] - mean_rgb[2]) / max(mean_rgb[0] + mean_rgb[2], 1e-9))  # -1..1
    hsv = rgb_to_hsv_arr(sample)
    # 스타일 지표: 캐릭터 고유색과 분리되는 전역 그레이딩 신호
    full_lum = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    hi_thresh = np.percentile(full_lum, 90)
    bright = arr[full_lum >= hi_thresh]
    warmth_bg = float((bright[:, 0].mean() - bright[:, 2].mean())
                      / max(bright[:, 0].mean() + bright[:, 2].mean(), 1e-9))
    highlight_lum = float(np.percentile(full_lum, 95) / 255.0)
    vivid_mask = hsv[..., 1] > 0.25
    vivid_saturation = float(hsv[vivid_mask, 1].mean()) if vivid_mask.any() else 0.0
    hue_hist, _ = np.histogram(hsv[vivid_mask, 0] if vivid_mask.any() else hsv[..., 0],
                               bins=12, range=(0, 360),
                               weights=hsv[vivid_mask, 1] if vivid_mask.any() else None)
    hue_hist = (hue_hist / max(hue_hist.sum(), 1e-9)).astype(float)
    lum = 0.299 * fg[:, 0] + 0.587 * fg[:, 1] + 0.114 * fg[:, 2]
    hist, _ = np.histogram(lum, bins=8, range=(0, 255))
    hist = (hist / max(hist.sum(), 1)).astype(float)

    # 에지 밀도 (Sobel) — 선 굵기 간이 추정
    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = gray[:, 2:] - gray[:, :-2]
    gy[1:-1, :] = gray[2:, :] - gray[:-2, :]
    grad = np.sqrt(gx ** 2 + gy ** 2)
    fg_grad = grad[mask]
    edge_density = float((fg_grad > 36).mean())
    mean_grad = float(fg_grad.mean())
    # 선 굵기 추정: 에지가 성기고(밀도 낮음) 그래디언트가 강할수록 굵은 선으로 추정
    line_thickness = float(np.clip(0.6 + 2.8 * (1 - min(edge_density * 6.0, 1.0)) + mean_grad / 120.0, 0.4, 6.0))

    return {
        "foreground_ratio": round(float(mask.mean()), 4),
        "bright_rgb": [round(float(v), 2) for v in bright.mean(axis=0)],
        "palette": kmeans_palette(sample, k=palette_k),
        "mean_rgb": [round(float(v), 2) for v in mean_rgb],
        "warmth": round(warmth, 4),
        "warmth_bg": round(warmth_bg, 4),
        "highlight_lum": round(highlight_lum, 4),
        "vivid_saturation": round(vivid_saturation, 4),
        "hue_hist12": [round(float(v), 4) for v in hue_hist],
        "saturation_mean": round(float(hsv[..., 1].mean()), 4),
        "saturation_std": round(float(hsv[..., 1].std()), 4),
        "brightness": {
            "mean": round(float(lum.mean() / 255.0), 4),
            "std": round(float(lum.std() / 255.0), 4),
            "p10": round(float(np.percentile(lum, 10) / 255.0), 4),
            "p50": round(float(np.percentile(lum, 50) / 255.0), 4),
            "p90": round(float(np.percentile(lum, 90) / 255.0), 4),
            "histogram8": [round(float(v), 4) for v in hist],
        },
        "edge_density": round(edge_density, 4),
        "mean_gradient": round(mean_grad, 2),
        "line_thickness_est": round(line_thickness, 3),
    }


def _agg(values):
    v = np.array(values, dtype=float)
    return {"mean": round(float(v.mean()), 4), "std": round(float(v.std()), 4),
            "min": round(float(v.min()), 4), "max": round(float(v.max()), 4)}


def build_genome(paths, palette_k=8):
    feats, skipped = [], []
    for p in paths:
        try:
            feats.append(extract_features(p, palette_k=6))
        except Exception as e:  # 깨진 파일은 건너뛰고 기록
            skipped.append({"file": str(p), "error": f"{type(e).__name__}: {e}"})
    if not feats:
        return None, skipped
    # 통합 팔레트: 각 이미지 팔레트 중심을 가중 표본으로 풀링해 재클러스터링
    pooled = []
    for f in feats:
        for c in f["palette"]:
            pooled.extend([c["rgb"]] * max(1, int(c["weight"] * 200)))
    merged_palette = kmeans_palette(np.array(pooled, dtype=float), k=palette_k, seed=7)
    hist_mean = np.mean([f["brightness"]["histogram8"] for f in feats], axis=0)
    genome = {
        "schema": SCHEMA,
        "genome_version": GENOME_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sample_count": len(feats),
        "source_files": [f["file"] for f in feats],
        "skipped_files": skipped,
        "palette": merged_palette,
        "warmth": _agg([f["warmth"] for f in feats]),
        "warmth_bg": _agg([f["warmth_bg"] for f in feats]),
        "highlight_lum": _agg([f["highlight_lum"] for f in feats]),
        "vivid_saturation": _agg([f["vivid_saturation"] for f in feats]),
        "brightness_p50": _agg([f["brightness"]["p50"] for f in feats]),
        "saturation_mean": _agg([f["saturation_mean"] for f in feats]),
        "brightness_mean": _agg([f["brightness"]["mean"] for f in feats]),
        "brightness_std": _agg([f["brightness"]["std"] for f in feats]),
        "brightness_histogram8_mean": [round(float(v), 4) for v in hist_mean],
        "edge_density": _agg([f["edge_density"] for f in feats]),
        "line_thickness_est": _agg([f["line_thickness_est"] for f in feats]),
        "per_image": feats,
    }
    return genome, skipped


# ---------------------------------------------------------------- 드리프트
def palette_distance(pal_a, pal_b):
    """가중 최근접 중심 거리(0..1 정규화). 양방향 평균."""
    if not pal_a or not pal_b:
        return 1.0
    def one_way(src, dst):
        total, wsum = 0.0, 0.0
        dst_rgb = np.array([c["rgb"] for c in dst], dtype=float)
        for c in src:
            d = np.sqrt(((dst_rgb - np.array(c["rgb"], dtype=float)) ** 2).sum(axis=1)).min()
            total += c["weight"] * d
            wsum += c["weight"]
        return total / max(wsum, 1e-9)
    return float((one_way(pal_a, pal_b) + one_way(pal_b, pal_a)) / 2 / 441.67)


def drift_report(genome, feat):
    """스타일 지표 기반 드리프트. 캐릭터 고유색 차이는 게놈 분산(z)과
    최근접 표본 거리로 흡수하고, 전역 그레이딩 이탈만 강하게 감점한다."""
    g = genome
    per = g.get("per_image", [])

    def z(val, agg, floor):
        return abs(val - agg["mean"]) / max(agg["std"], floor)

    # 팔레트: 게놈 표본 중 가장 가까운 팔레트/색상 분포까지의 거리
    if per:
        nn_pal = min(palette_distance(feat["palette"], p["palette"]) for p in per)
        fh = np.array(feat["hue_hist12"])
        nn_hue = min(float(1 - np.minimum(fh, np.array(p["hue_hist12"])).sum()) for p in per)
        hist = np.array(feat["brightness"]["histogram8"])
        nn_hist = min(float(1 - np.minimum(hist, np.array(p["brightness"]["histogram8"])).sum()) for p in per)
    else:
        nn_pal = palette_distance(feat["palette"], g["palette"])
        nn_hue, nn_hist = 0.5, 0.5

    wbg_diff = abs(feat["warmth_bg"] - g["warmth_bg"]["mean"])
    wbg_z = z(feat["warmth_bg"], g["warmth_bg"], 0.01)
    hl_diff = abs(feat["highlight_lum"] - g["highlight_lum"]["mean"])
    hl_z = z(feat["highlight_lum"], g["highlight_lum"], 0.01)
    viv_z = z(feat["vivid_saturation"], g["vivid_saturation"], 0.05)
    edge_z = z(feat["edge_density"], g["edge_density"], 0.03)
    thick_z = z(feat["line_thickness_est"], g["line_thickness_est"], 0.05)

    components = {
        "palette": {"value": round(nn_pal, 4), "hue_nn_dist": round(nn_hue, 4),
                    "penalty": round(min(25.0, nn_pal * 130 + nn_hue * 28), 2),
                    "detail": f"최근접 팔레트 거리 {nn_pal:.3f}, 색상분포 거리 {nn_hue:.3f}"},
        "warmth": {"value": round(feat["warmth_bg"], 4), "genome_mean": g["warmth_bg"]["mean"],
                   "diff": round(wbg_diff, 4), "z": round(wbg_z, 2),
                   "penalty": round(min(25.0, max(0.0, wbg_z - 2) * 6 + wbg_diff * 55), 2),
                   "detail": f"배경 색온도 {feat['warmth_bg']:+.3f} vs 게놈 {g['warmth_bg']['mean']:+.3f} (전경 {feat['warmth']:+.3f})"},
        "brightness": {"value": feat["highlight_lum"], "genome_mean": g["highlight_lum"]["mean"],
                       "diff": round(hl_diff, 4), "z": round(hl_z, 2),
                       "penalty": round(min(25.0, hl_diff * 65 + max(0.0, hl_z - 2) * 4), 2),
                       "detail": f"하이라이트 밝기 {feat['highlight_lum']:.3f} vs 게놈 {g['highlight_lum']['mean']:.3f} (전경 평균 {feat['brightness']['mean']:.3f})"},
        "saturation": {"value": feat["vivid_saturation"], "genome_mean": g["vivid_saturation"]["mean"],
                       "z": round(viv_z, 2),
                       "penalty": round(min(18.0, max(0.0, viv_z - 1.5) * 7), 2),
                       "detail": f"선명 채도 {feat['vivid_saturation']:.3f} vs 게놈 {g['vivid_saturation']['mean']:.3f}"},
        "histogram": {"value": round(nn_hist, 4), "penalty": round(min(15.0, nn_hist * 34), 2),
                      "detail": f"최근접 명암 히스토그램 거리 {nn_hist:.3f}"},
        "edge": {"value": feat["edge_density"], "genome_mean": g["edge_density"]["mean"],
                 "z": round(edge_z, 2), "penalty": round(min(15.0, max(0.0, edge_z - 1.5) * 6), 2),
                 "detail": f"에지 밀도 {feat['edge_density']:.3f} vs 게놈 {g['edge_density']['mean']:.3f}"},
        "line_thickness": {"value": feat["line_thickness_est"], "genome_mean": g["line_thickness_est"]["mean"],
                           "z": round(thick_z, 2), "penalty": round(min(10.0, max(0.0, thick_z - 1.5) * 5), 2),
                           "detail": f"선 굵기 추정 {feat['line_thickness_est']:.2f} vs 게놈 {g['line_thickness_est']['mean']:.2f}"},
    }
    total_penalty = sum(c["penalty"] for c in components.values())
    score = round(max(0.0, 100.0 - total_penalty), 2)
    deviations = [f"{name}: {c['detail']} (감점 {c['penalty']})"
                  for name, c in components.items() if c["penalty"] >= 8 or c.get("z", 0) > 2.5]
    verdict = "PASS" if score >= 70 else ("WARN" if score >= 50 else "DRIFT")
    suggestions = []
    if components["warmth"]["penalty"] >= 8:
        suggestions.append("색온도 LUT 보정(transplant)으로 R/B 게인을 게놈 쪽으로 이동")
    if components["brightness"]["penalty"] >= 8 or components["histogram"]["penalty"] >= 8:
        suggestions.append("밝기 감마 LUT로 명암 분포를 게놈 평균에 맞춤")
    if components["saturation"]["penalty"] >= 8:
        suggestions.append("채도 스케일 조정으로 게놈 채도 평균에 맞춤")
    if components["palette"]["penalty"] >= 8:
        suggestions.append("팔레트 이탈: 게놈 팔레트 색상으로 재생성 또는 강한 색보정 필요")
    if components["edge"]["penalty"] >= 8:
        suggestions.append("선 굵기/디테일 밀도가 다름: 재생성 시 선 굵기 프롬프트 조정 권장")
    return {"score": score, "verdict": verdict, "components": components,
            "deviations": deviations, "suggestions": suggestions, "features": feat}


# ---------------------------------------------------------------- 이식 (LUT 보정)
def white_balance_gains(genome, feat):
    """밝은 픽셀(배경·하이라이트) 채널 평균을 게놈 하이라이트 수준으로 정규화하는 게인.
    클리핑된 채널은 낮추지 않고 부족한 채널을 끌어올려 흰 배경을 복원한다."""
    target = genome["highlight_lum"]["mean"] * 255.0
    gains = [float(np.clip(target / max(c, 1.0), 0.45, 2.2)) for c in feat["bright_rgb"]]
    return gains


def build_luts(genome, feat):
    """화이트밸런스 이후 상태(feat) 기준의 감마·밝기·채도 LUT 파라미터."""
    bright_gain = float(np.clip(genome["highlight_lum"]["mean"] / max(feat["highlight_lum"], 0.02), 0.85, 1.2))
    pt = float(np.clip(genome["brightness_p50"]["mean"], 0.05, 0.95))
    pc = float(np.clip(feat["brightness"]["p50"], 0.05, 0.95))
    gamma_raw = math.log(pt) / math.log(pc) if abs(math.log(pc)) > 1e-6 else 1.0
    gamma = float(np.clip(1 + (gamma_raw - 1) * 0.5, 0.78, 1.3))
    sat_scale = float(np.clip(genome["vivid_saturation"]["mean"] / max(feat["vivid_saturation"], 0.01), 0.6, 1.6))
    xs = np.arange(256) / 255.0
    lut = (np.clip((xs ** gamma) * bright_gain, 0, 1) * 255).astype(np.uint8)
    return {"brightness_gain": round(bright_gain, 3), "gamma": round(gamma, 3),
            "saturation_scale": round(sat_scale, 3)}, lut


def transplant(genome, image_path, out_path):
    feat = extract_features(image_path)
    with Image.open(image_path) as im:
        im.load()
        rgb = np.asarray(im.convert("RGB")).astype(np.float64)
    # 1) 화이트밸런스: 밝은 픽셀 기준 채널 정규화 (색온도 이식)
    gains = white_balance_gains(genome, feat)
    rgb = np.clip(rgb * np.array(gains), 0, 255)
    # 2) 보정된 상태에서 재측정해 감마·채도 LUT 결정 (2패스)
    small = np.asarray(Image.fromarray(rgb.astype(np.uint8)).resize(
        (min(384, rgb.shape[1]), min(384, rgb.shape[0])), Image.LANCZOS)).astype(np.float64) \
        if max(rgb.shape[:2]) > 384 else rgb
    feat2 = extract_features_from_array(small)
    params, lut = build_luts(genome, feat2)
    params = {"wb_gains_rgb": [round(g, 3) for g in gains], **params}
    hsv = rgb_to_hsv_arr(rgb)
    hsv[..., 1] = np.clip(hsv[..., 1] * params["saturation_scale"], 0, 1)
    rgb = hsv_to_rgb_arr(hsv)
    out = lut[rgb.astype(np.uint8)]
    out_im = Image.fromarray(out.astype(np.uint8))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if out_path.suffix.lower() in (".webp",):
        out_im.save(out_path, "WEBP", quality=92)
    elif out_path.suffix.lower() in (".jpg", ".jpeg"):
        out_im.save(out_path, "JPEG", quality=92)
    else:
        out_im.save(out_path, "PNG")
    before = drift_report(genome, feat)
    after_feat = extract_features(out_path)
    after = drift_report(genome, after_feat)
    return {"input": str(image_path), "output": str(out_path), "lut_params": params,
            "drift_before": {"score": before["score"], "verdict": before["verdict"]},
            "drift_after": {"score": after["score"], "verdict": after["verdict"]},
            "improvement": round(after["score"] - before["score"], 2)}


# ---------------------------------------------------------------- 표정 발급
def known_stems():
    if not IMG_DIR.exists():
        return []
    return sorted(p.name.replace("-model-sheet.webp", "")
                  for p in IMG_DIR.glob("*-model-sheet.webp")
                  if "-v1" not in p.name)


def expressions_for(stem):
    stems = known_stems()
    sheet = IMG_DIR / f"{stem}-model-sheet.webp"
    if stems and stem not in stems:
        return None
    have = [e for e in EXPRESSIONS_12 if e["existing"]]
    missing = [e for e in EXPRESSIONS_12 if not e["existing"]]
    return {
        "stem": stem,
        "name_ko": STEM_KO.get(stem, stem),
        "reference_sheet": str(sheet) if sheet.exists() else None,
        "matrix_total": len(EXPRESSIONS_12),
        "have": [{"id": e["id"], "ko": e["ko"]} for e in have],
        "missing": [{"id": e["id"], "ko": e["ko"], "prompt_en": expression_prompt(stem, e)} for e in missing],
        "missing_count": len(missing),
    }


# ---------------------------------------------------------------- CLI
def load_genome(path):
    g = json.loads(Path(path).read_text(encoding="utf-8"))
    if g.get("schema") != SCHEMA or "genome_version" not in g:
        raise ValueError("스타일 게놈 JSON이 아닙니다 (schema/genome_version 확인)")
    return g


def main(argv=None):
    ap = argparse.ArgumentParser(prog="style_genome.py", description="스타일 게놈 랩")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("build", help="이미지 집합에서 게놈 생성")
    p.add_argument("images", nargs="*", help="이미지 파일들")
    p.add_argument("-o", "--output", default="genome.json")
    p.add_argument("--k", type=int, default=8, help="통합 팔레트 클러스터 수")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("drift", help="새 자산의 드리프트 측정")
    p.add_argument("genome")
    p.add_argument("image")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("transplant", help="LUT 보정으로 게놈 쪽에 이식")
    p.add_argument("genome")
    p.add_argument("image")
    p.add_argument("-o", "--output", required=True)
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("expressions", help="표정 12종 빈칸·프롬프트 발급")
    p.add_argument("stem", nargs="?", default=None)
    p.add_argument("--all", action="store_true", help="전 캐릭터 매트릭스 요약")
    p.add_argument("-o", "--output", default=None)
    p.add_argument("--md", action="store_true", help="마크다운으로 출력")

    args = ap.parse_args(argv)

    if args.cmd == "build":
        if not args.images:
            print(json.dumps({"error": "empty_input", "message": "이미지가 없습니다. build <이미지들...> 형태로 입력하세요."}, ensure_ascii=False))
            return 2
        genome, skipped = build_genome(args.images, palette_k=args.k)
        if genome is None:
            print(json.dumps({"error": "no_valid_images", "skipped_files": skipped}, ensure_ascii=False))
            return 2
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(genome, ensure_ascii=False, indent=2), encoding="utf-8")
        summary = {"genome": str(out), "genome_version": genome["genome_version"],
                   "sample_count": genome["sample_count"], "skipped": len(skipped),
                   "palette": genome["palette"], "warmth": genome["warmth"],
                   "brightness_mean": genome["brightness_mean"]}
        print(json.dumps(summary, ensure_ascii=False, indent=2) if args.json else
              f"게놈 생성 완료: {out} (표본 {genome['sample_count']}장, 건너뜀 {len(skipped)}장, 버전 {genome['genome_version']})")
        return 0

    if args.cmd == "drift":
        try:
            genome = load_genome(args.genome)
        except Exception as e:
            print(json.dumps({"error": "genome_load_failed", "message": str(e)}, ensure_ascii=False))
            return 2
        try:
            feat = extract_features(args.image)
        except Exception as e:
            print(json.dumps({"error": "image_unreadable", "file": args.image,
                              "message": f"{type(e).__name__}: {e}", "verdict": "ERROR"}, ensure_ascii=False))
            return 3
        rep = drift_report(genome, feat)
        rep["file"] = args.image
        rep["genome_version"] = genome["genome_version"]
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(f"{args.image}: 점수 {rep['score']} / 판정 {rep['verdict']}")
            for d in rep["deviations"]:
                print(f"  이탈: {d}")
            for s in rep["suggestions"]:
                print(f"  제안: {s}")
        return 0

    if args.cmd == "transplant":
        try:
            genome = load_genome(args.genome)
        except Exception as e:
            print(json.dumps({"error": "genome_load_failed", "message": str(e)}, ensure_ascii=False))
            return 2
        try:
            result = transplant(genome, args.image, args.output)
        except Exception as e:
            print(json.dumps({"error": "image_unreadable", "file": args.image,
                              "message": f"{type(e).__name__}: {e}"}, ensure_ascii=False))
            return 3
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else
              f"이식 완료: {result['output']} (드리프트 {result['drift_before']['score']} -> {result['drift_after']['score']}, 개선 {result['improvement']:+})")
        return 0

    if args.cmd == "expressions":
        if args.all:
            matrix = [expressions_for(s) for s in known_stems()]
            payload = {"matrix": [m for m in matrix if m],
                       "expressions_12": [{"id": e["id"], "ko": e["ko"], "existing": e["existing"]} for e in EXPRESSIONS_12]}
            text = json.dumps(payload, ensure_ascii=False, indent=2)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"전 캐릭터 표정 매트릭스 저장: {args.output} ({len(payload['matrix'])}명)")
            else:
                print(text)
            return 0
        if not args.stem:
            print(json.dumps({"error": "missing_stem", "message": "캐릭터 stem 또는 --all 이 필요합니다."}, ensure_ascii=False))
            return 2
        result = expressions_for(args.stem)
        if result is None:
            print(json.dumps({"error": "unknown_stem", "stem": args.stem,
                              "known_sample": known_stems()[:10]}, ensure_ascii=False))
            return 2
        if args.md:
            lines = [f"# {result['name_ko']} ({result['stem']}) 표정 12종 매트릭스", "",
                     f"- 보유 {len(result['have'])}종: " + ", ".join(h["ko"] for h in result["have"]),
                     f"- 빈칸 {result['missing_count']}종", ""]
            for m in result["missing"]:
                lines += [f"## {m['ko']} ({m['id']})", "", f"```\n{m['prompt_en']}\n```", ""]
            text = "\n".join(lines)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"표정 프롬프트 저장: {args.output}")
            else:
                print(text)
        else:
            text = json.dumps(result, ensure_ascii=False, indent=2)
            if args.output:
                Path(args.output).write_text(text, encoding="utf-8")
                print(f"표정 빈칸 목록 저장: {args.output} (빈칸 {result['missing_count']}종)")
            else:
                print(text)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
