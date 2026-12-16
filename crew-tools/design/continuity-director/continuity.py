#!/usr/bin/env python3
"""키프레임 연속성 디렉터 (Keyframe Continuity Director).

두 키프레임 이미지 쌍의 샷 경계 연속성을 검사한다.

검사 항목:
  - 배경: 테두리(배경 추정) 색상 히스토그램 유사도 + 평균색 거리
  - 조명: 밝기(휘도) 차이 + 색온도 프록시(R/B 따뜻함) 차이
  - 캐릭터 위치: 전경 중심 좌표 이동량 + 전경 면적 변화
  - 소품·주요 색상: 전경 색상 히스토그램 교집합 + 대표색 매칭
  - 180도 축: 좌우 반전본과의 픽셀 대조로 화면 방향 반전 탐지

연속성 점수 0~100. 위반이 있으면 중간 브리지 키프레임 생성 프롬프트(영어)를 출력한다.

사용법:
  python3 continuity.py check frameA.webp frameB.webp [--json]

종료 코드: 0 = 통과(80점 이상), 2 = 경고(60~79점), 1 = 반려(60점 미만) 또는 입력 오류.
의존성: PIL + numpy (표준 라이브러리 외 추가 설치 없음).
"""

import argparse
import json
import math
import os
import sys

import numpy as np
from PIL import Image, UnidentifiedImageError

NORM_SIZE = 256          # 분석용 정규화 크기 (해상도 차이 쌍을 같은 기준으로 대조)
MIRROR_SIZE = 64         # 좌우 반전 대조용 축소 크기
PASS_MIN = 80.0
WARN_MIN = 60.0

# 항목 가중치 (합 100)
WEIGHTS = {
    "background": 30.0,
    "lighting": 20.0,
    "position": 20.0,
    "colors": 20.0,
    "axis": 10.0,
}


# ----------------------------------------------------------------------------
# 입력 처리
# ----------------------------------------------------------------------------

class InputError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def load_image(path):
    """이미지를 읽어 RGB numpy 배열로 반환. 오류는 InputError로 변환한다."""
    if not os.path.isfile(path):
        raise InputError("missing_file", f"file not found: {path}")
    try:
        with Image.open(path) as img:
            img.load()
            rgb = img.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise InputError("broken_file", f"cannot decode image: {path} ({exc})")
    return rgb


def normalize(img, size=NORM_SIZE):
    """해상도가 달라도 같은 기준으로 비교할 수 있게 정사각으로 정규화한다."""
    return np.asarray(img.resize((size, size), Image.LANCZOS)).astype(np.float64)


# ----------------------------------------------------------------------------
# 특징 추출
# ----------------------------------------------------------------------------

def border_mask(h, w, frac=0.12):
    """테두리 영역 마스크. 배경 색상 추정에 쓴다."""
    m = np.zeros((h, w), dtype=bool)
    b = max(1, int(round(min(h, w) * frac)))
    m[:b, :] = True
    m[-b:, :] = True
    m[:, :b] = True
    m[:, -b:] = True
    return m


def rgb_hist(pixels, bins=4):
    """RGB 큐브 히스토그램 (bins^3). pixels: (N,3) 0~255."""
    if len(pixels) == 0:
        return np.zeros(bins ** 3)
    idx = np.clip((pixels / 256.0 * bins).astype(int), 0, bins - 1)
    flat = idx[:, 0] * bins * bins + idx[:, 1] * bins + idx[:, 2]
    hist = np.bincount(flat, minlength=bins ** 3).astype(np.float64)
    total = hist.sum()
    return hist / total if total > 0 else hist


def hist_intersection(h1, h2):
    return float(np.minimum(h1, h2).sum())


def hsv_hue_hist(arr, mask, bins=36):
    """채도가 있는 픽셀의 색상(Hue) 히스토그램. arr: (H,W,3) 0~255."""
    px = arr[mask]
    if len(px) == 0:
        return np.zeros(bins), 0
    r, g, b = px[:, 0] / 255.0, px[:, 1] / 255.0, px[:, 2] / 255.0
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    diff = mx - mn
    sat = np.where(mx > 0, diff / np.maximum(mx, 1e-9), 0.0)
    keep = (sat > 0.15) & (mx > 0.08)
    if keep.sum() < 20:
        return np.zeros(bins), int(keep.sum())
    r, g, b, mx, diff = r[keep], g[keep], b[keep], mx[keep], diff[keep]
    hue = np.zeros_like(mx)
    nz = diff > 1e-9
    # r이 최대
    sel = nz & (mx == r)
    hue[sel] = (60.0 * ((g[sel] - b[sel]) / diff[sel]) + 360.0) % 360.0
    sel = nz & (mx == g)
    hue[sel] = 60.0 * ((b[sel] - r[sel]) / diff[sel]) + 120.0
    sel = nz & (mx == b)
    hue[sel] = 60.0 * ((r[sel] - g[sel]) / diff[sel]) + 240.0
    hist = np.bincount(np.clip((hue / 360.0 * bins).astype(int), 0, bins - 1),
                       minlength=bins).astype(np.float64)
    total = hist.sum()
    return (hist / total if total > 0 else hist), int(keep.sum())


def extract_features(arr):
    """정규화된 (H,W,3) 배열에서 연속성 검사 특징을 추출한다."""
    h, w = arr.shape[:2]
    bm = border_mask(h, w)
    border_px = arr[bm]
    bg_color = np.median(border_px, axis=0)          # 배경 대표색 (테두리 중앙값)
    bg_hist = rgb_hist(border_px, bins=4)
    bg_mean = border_px.mean(axis=0)

    # 조명: 전체 평균 휘도와 R/B 따뜻함
    mean_rgb = arr.reshape(-1, 3).mean(axis=0)
    brightness = float(0.299 * mean_rgb[0] + 0.587 * mean_rgb[1] + 0.114 * mean_rgb[2]) / 255.0
    warmth = float((mean_rgb[0] - mean_rgb[2]) / (mean_rgb[0] + mean_rgb[2] + 1e-9))

    # 전경 마스크: 배경 대표색과 충분히 다른 픽셀.
    # 배경 자체에 질감(줄무늬·그라데이션)이 있으면 테두리 분산만큼 임계값을 올려
    # 배경 질감을 전경으로 오인하지 않는다.
    dist = np.sqrt(((arr - bg_color) ** 2).sum(axis=2))
    border_dist = np.sqrt(((border_px - bg_color) ** 2).sum(axis=1))
    fg_threshold = min(90.0, max(42.0, float(np.percentile(border_dist, 90)) + 15.0))
    fg = dist > fg_threshold
    fg_ratio = float(fg.mean())
    ys, xs = np.nonzero(fg)
    if len(xs) >= 20:
        cx = float(xs.mean() / w)
        cy = float(ys.mean() / h)
        bbox = (float(xs.min() / w), float(ys.min() / h),
                float(xs.max() / w), float(ys.max() / h))
        # 좌우 질량 비대칭 (축 반전 보조 신호)
        left_mass = float((xs < w / 2).mean())
        asymmetry = left_mass - 0.5
    else:
        cx, cy, bbox, asymmetry = 0.5, 0.5, (0.0, 0.0, 1.0, 1.0), 0.0

    # 전경 색상 (캐릭터·소품 주요 색상)
    fg_px = arr[fg] if fg.any() else arr.reshape(-1, 3)
    fg_hist = rgb_hist(fg_px, bins=4)
    hue_hist, hue_n = hsv_hue_hist(arr, fg)

    # 전경 대표색 상위 6개 (양자화 셀 중심 + 질량)
    q = np.clip((fg_px / 256.0 * 8).astype(int), 0, 7)
    flat = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    counts = np.bincount(flat, minlength=512).astype(np.float64)
    order = np.argsort(counts)[::-1][:6]
    top_colors = []
    for cell in order:
        if counts[cell] <= 0:
            continue
        cr, cg, cb = int(cell) // 64, (int(cell) // 8) % 8, int(cell) % 8
        center = np.array([(cr + 0.5) * 32, (cg + 0.5) * 32, (cb + 0.5) * 32])
        top_colors.append((center, float(counts[cell] / counts.sum())))

    return {
        "bg_color": bg_color, "bg_hist": bg_hist, "bg_mean": bg_mean,
        "brightness": brightness, "warmth": warmth,
        "fg_ratio": fg_ratio, "cx": cx, "cy": cy, "bbox": bbox,
        "asymmetry": asymmetry, "fg_hist": fg_hist,
        "hue_hist": hue_hist, "hue_n": hue_n, "top_colors": top_colors,
    }


# ----------------------------------------------------------------------------
# 항목별 채점
# ----------------------------------------------------------------------------

def clamp(v, lo=0.0, hi=100.0):
    return float(max(lo, min(hi, v)))


def score_background(fa, fb):
    inter = hist_intersection(fa["bg_hist"], fb["bg_hist"])
    mean_dist = float(np.sqrt(((fa["bg_mean"] - fb["bg_mean"]) ** 2).sum()))
    mean_sim = clamp(100.0 - mean_dist / 441.67 * 100.0)
    score = clamp(0.7 * inter * 100.0 + 0.3 * mean_sim)
    return score, {"hist_intersection": round(inter, 4),
                   "bg_mean_distance": round(mean_dist, 2),
                   "bg_color_a": [round(float(v), 1) for v in fa["bg_color"]],
                   "bg_color_b": [round(float(v), 1) for v in fb["bg_color"]]}


def score_lighting(fa, fb):
    d_bright = abs(fa["brightness"] - fb["brightness"])
    d_warm = abs(fa["warmth"] - fb["warmth"])
    score = clamp(100.0 - d_bright * 300.0 - d_warm * 250.0)
    return score, {"brightness_a": round(fa["brightness"], 4),
                   "brightness_b": round(fb["brightness"], 4),
                   "brightness_diff": round(d_bright, 4),
                   "warmth_a": round(fa["warmth"], 4),
                   "warmth_b": round(fb["warmth"], 4),
                   "warmth_diff": round(d_warm, 4)}


def score_position(fa, fb):
    dx = fb["cx"] - fa["cx"]
    dy = fb["cy"] - fa["cy"]
    move = math.hypot(dx, dy)
    area_ratio = (fb["fg_ratio"] + 1e-9) / (fa["fg_ratio"] + 1e-9)
    area_penalty = abs(math.log(area_ratio)) * 25.0
    score = clamp(100.0 - move * 220.0 - area_penalty)
    return score, {"centroid_a": [round(fa["cx"], 4), round(fa["cy"], 4)],
                   "centroid_b": [round(fb["cx"], 4), round(fb["cy"], 4)],
                   "movement": round(move, 4),
                   "fg_ratio_a": round(fa["fg_ratio"], 4),
                   "fg_ratio_b": round(fb["fg_ratio"], 4)}


def score_colors(fa, fb):
    fg_inter = hist_intersection(fa["fg_hist"], fb["fg_hist"])
    if fa["hue_n"] >= 20 and fb["hue_n"] >= 20:
        hue_inter = hist_intersection(fa["hue_hist"], fb["hue_hist"])
        inter = 0.5 * fg_inter + 0.5 * hue_inter
    else:
        hue_inter = None
        inter = fg_inter
    score = clamp(100.0 * (inter ** 1.3))

    # 대표색 매칭: A의 주요 색상이 B에서 사라졌는지 (소품 색상 변경 신호)
    unmatched = []
    for color, mass in fa["top_colors"]:
        if mass < 0.10:
            continue
        best = min((float(np.sqrt(((color - c2) ** 2).sum()))
                    for c2, _ in fb["top_colors"]), default=999.0)
        if best > 60.0:
            unmatched.append({"color_a": [round(float(v), 1) for v in color],
                              "mass": round(mass, 4), "nearest_distance": round(best, 1)})
    if unmatched:
        score = clamp(score - 12.0 * len(unmatched))
    return score, {"fg_hist_intersection": round(fg_inter, 4),
                   "hue_hist_intersection": (round(hue_inter, 4) if hue_inter is not None else None),
                   "unmatched_top_colors": unmatched,
                   "top_colors_a": [[round(float(v), 1) for v in c] for c, _ in fa["top_colors"]],
                   "top_colors_b": [[round(float(v), 1) for v in c] for c, _ in fb["top_colors"]]}


def score_axis(img_a, img_b, fa, fb):
    """좌우 반전 대조: B가 A의 거울상과 더 닮았으면 180도 축 위반으로 본다."""
    a = np.asarray(img_a.resize((MIRROR_SIZE, MIRROR_SIZE), Image.LANCZOS)).astype(np.float64)
    b = np.asarray(img_b.resize((MIRROR_SIZE, MIRROR_SIZE), Image.LANCZOS)).astype(np.float64)
    diff_orig = float(np.abs(a - b).mean() / 255.0)
    diff_flip = float(np.abs(a[:, ::-1, :] - b).mean() / 255.0)
    ratio = diff_flip / diff_orig if diff_orig > 1e-9 else 1.0

    centroid_flip = (abs(fa["cx"] + fb["cx"] - 1.0) < 0.18
                     and abs(fa["cx"] - 0.5) > 0.08
                     and abs(fb["cx"] - 0.5) > 0.08
                     and (fa["cx"] - 0.5) * (fb["cx"] - 0.5) < 0)
    asymmetry_flip = (fa["asymmetry"] * fb["asymmetry"] < 0
                      and abs(fa["asymmetry"]) > 0.04 and abs(fb["asymmetry"]) > 0.04)

    # 축 반전은 세로 위치가 대체로 유지된 채 좌우만 뒤집힌다.
    # 대각선 위치 급이동(세로 이동 동반)을 축 위반으로 오탐하지 않도록 세로 근접을 요구한다.
    vertical_close = abs(fa["cy"] - fb["cy"]) < 0.12
    violation = False
    suspect = False
    if diff_orig > 0.04 and ratio < 0.55:
        violation = True
    elif diff_orig > 0.04 and ratio < 0.75 and vertical_close and (centroid_flip or asymmetry_flip):
        violation = True
    elif diff_orig > 0.04 and ratio < 0.70 and vertical_close:
        suspect = True

    if violation:
        score = 0.0
    elif suspect:
        score = 50.0
    else:
        score = 100.0
    return score, {"diff_original": round(diff_orig, 4),
                   "diff_mirrored": round(diff_flip, 4),
                   "mirror_ratio": round(ratio, 4),
                   "centroid_flip": bool(centroid_flip),
                   "asymmetry_flip": bool(asymmetry_flip),
                   "axis_violation": bool(violation),
                   "axis_suspect": bool(suspect)}


# ----------------------------------------------------------------------------
# 브리지 키프레임 프롬프트 (영어)
# ----------------------------------------------------------------------------

_BASIC_COLORS = [
    ("black", (0, 0, 0)), ("white", (255, 255, 255)), ("gray", (128, 128, 128)),
    ("red", (220, 40, 40)), ("orange", (240, 140, 30)), ("yellow", (240, 210, 60)),
    ("green", (60, 170, 80)), ("teal", (40, 170, 170)), ("blue", (60, 100, 220)),
    ("purple", (140, 80, 200)), ("pink", (240, 150, 190)), ("brown", (140, 90, 50)),
    ("cream", (245, 235, 205)), ("sky blue", (140, 200, 240)),
]


def color_name(rgb):
    arr = np.asarray(rgb, dtype=np.float64)
    best, best_d = "neutral", 1e18
    for name, ref in _BASIC_COLORS:
        d = float(((arr - np.asarray(ref)) ** 2).sum())
        if d < best_d:
            best, best_d = name, d
    hexs = "#%02X%02X%02X" % tuple(int(max(0, min(255, round(v)))) for v in arr)
    return f"{best} ({hexs})"


def position_desc(cx, cy):
    horiz = "left side" if cx < 0.38 else ("right side" if cx > 0.62 else "center")
    vert = "upper" if cy < 0.38 else ("lower" if cy > 0.62 else "middle")
    return f"{vert}-{horiz} of the frame"


def lighting_desc(brightness, warmth):
    light = "bright" if brightness > 0.62 else ("dim" if brightness < 0.38 else "mid-level")
    temp = "warm" if warmth > 0.08 else ("cool" if warmth < -0.08 else "neutral")
    return f"{light}, {temp}-toned lighting"


def build_bridge_prompt(fa, fb, violations, axis_detail):
    """위반 항목을 메우는 중간 프레임 생성 프롬프트(영어)를 만든다."""
    if not violations:
        return None
    parts = ["Single intermediate bridge keyframe between Shot A and Shot B, "
             "same character identity, outfit design and anime art style as both shots, "
             "seamless visual continuity, no text, no watermark."]
    codes = {v["code"] for v in violations}
    if "background_change" in codes:
        parts.append(
            f"Blend the background halfway from the {color_name(fa['bg_color'])} setting of Shot A "
            f"toward the {color_name(fb['bg_color'])} setting of Shot B, keeping the horizon line "
            "and set geometry consistent so the background change reads as a gradual camera move.")
    if "lighting_shift" in codes:
        parts.append(
            f"Ease the lighting from {lighting_desc(fa['brightness'], fa['warmth'])} in Shot A "
            f"to {lighting_desc(fb['brightness'], fb['warmth'])} in Shot B, with soft shadows "
            "and no abrupt exposure jump.")
    if "position_jump" in codes:
        parts.append(
            f"Place the character midway along a natural movement arc from the "
            f"{position_desc(fa['cx'], fa['cy'])} in Shot A to the "
            f"{position_desc(fb['cx'], fb['cy'])} in Shot B, preserving body scale, "
            "ground contact and eyeline direction.")
    if codes & {"main_color_change", "prop_color_change"}:
        top_a = color_name(fa["top_colors"][0][0]) if fa["top_colors"] else "the original palette"
        top_b = color_name(fb["top_colors"][0][0]) if fb["top_colors"] else "the new palette"
        parts.append(
            f"Shift the dominant character and prop colors gradually from {top_a} toward {top_b}, "
            "keeping every prop present and recognizable so the color change feels intentional.")
    if "axis_180_violation" in codes or "axis_suspect" in codes:
        side = "left" if fa["cx"] <= 0.5 else "right"
        parts.append(
            f"Restore the original screen direction: keep the character on the {side} side of the "
            "frame in a near-frontal neutral pose, facing the camera, so the 180-degree axis is "
            "re-established before Shot B and the left-right reversal disappears.")
    if "scale_change" in codes:
        parts.append("Match the character's on-screen size halfway between the two shots, "
                     "as if the camera dollied smoothly.")
    return " ".join(parts)


# ----------------------------------------------------------------------------
# 검사 본체
# ----------------------------------------------------------------------------

def check_pair(path_a, path_b):
    img_a = load_image(path_a)
    img_b = load_image(path_b)
    fa = extract_features(normalize(img_a))
    fb = extract_features(normalize(img_b))

    bg_score, bg_detail = score_background(fa, fb)
    li_score, li_detail = score_lighting(fa, fb)
    po_score, po_detail = score_position(fa, fb)
    co_score, co_detail = score_colors(fa, fb)
    ax_score, ax_detail = score_axis(img_a, img_b, fa, fb)

    total = (bg_score * WEIGHTS["background"] + li_score * WEIGHTS["lighting"]
             + po_score * WEIGHTS["position"] + co_score * WEIGHTS["colors"]
             + ax_score * WEIGHTS["axis"]) / 100.0

    violations = []
    if bg_score < 55.0:
        violations.append({"code": "background_change", "item": "background",
                           "score": round(bg_score, 1),
                           "message": "background color/histogram changed sharply across the cut"})
    if li_score < 65.0:
        violations.append({"code": "lighting_shift", "item": "lighting",
                           "score": round(li_score, 1),
                           "message": "brightness or color temperature jumped across the cut"})
    if po_detail["movement"] > 0.18:
        violations.append({"code": "position_jump", "item": "position",
                           "score": round(po_score, 1),
                           "message": f"character centroid moved {po_detail['movement']:.2f} of frame size"})
    area_ratio = (fb["fg_ratio"] + 1e-9) / (fa["fg_ratio"] + 1e-9)
    if area_ratio > 1.8 or area_ratio < 1 / 1.8:
        violations.append({"code": "scale_change", "item": "position",
                           "score": round(po_score, 1),
                           "message": f"foreground area ratio changed x{area_ratio:.2f}"})
    if co_detail["unmatched_top_colors"]:
        violations.append({"code": "prop_color_change", "item": "colors",
                           "score": round(co_score, 1),
                           "message": "a dominant character/prop color disappeared across the cut"})
    if co_score < 65.0:
        violations.append({"code": "main_color_change", "item": "colors",
                           "score": round(co_score, 1),
                           "message": "foreground main-color distribution changed sharply"})
    if ax_detail["axis_violation"]:
        violations.append({"code": "axis_180_violation", "item": "axis",
                           "score": round(ax_score, 1),
                           "message": "left-right screen direction reversed (180-degree axis crossed)"})
    elif ax_detail["axis_suspect"]:
        violations.append({"code": "axis_suspect", "item": "axis",
                           "score": round(ax_score, 1),
                           "message": "mirrored frame matches better; possible axis crossing, verify visually"})

    # 캡 규칙: 치명 항목 하나가 총점에 희석되지 않게 한다
    caps = []
    if ax_detail["axis_violation"]:
        caps.append(59.0)
    if bg_score < 35.0:
        caps.append(69.0)
    if li_score < 35.0:
        caps.append(69.0)
    if po_detail["movement"] > 0.35:
        caps.append(69.0)
    if co_score < 40.0:
        caps.append(69.0)
    if violations:
        # 위반이 하나라도 있으면 통과로 처리하지 않는다 (최소 경고).
        caps.append(79.0)
    if caps:
        total = min(total, min(caps))

    total = round(clamp(total), 1)
    if total >= PASS_MIN:
        verdict, exit_code = "pass", 0
    elif total >= WARN_MIN:
        verdict, exit_code = "warn", 2
    else:
        verdict, exit_code = "reject", 1

    bridge = build_bridge_prompt(fa, fb, violations, ax_detail)

    return {
        "score": total,
        "verdict": verdict,
        "exit_code": exit_code,
        "files": {"a": path_a, "b": path_b},
        "items": {
            "background": {"score": round(bg_score, 1), **bg_detail},
            "lighting": {"score": round(li_score, 1), **li_detail},
            "position": {"score": round(po_score, 1), **po_detail},
            "colors": {"score": round(co_score, 1), **co_detail},
            "axis": {"score": round(ax_score, 1), **ax_detail},
        },
        "violations": violations,
        "bridge_prompt": bridge,
    }


def print_human(result):
    print(f"continuity score: {result['score']}/100  verdict: {result['verdict']}")
    for name, item in result["items"].items():
        print(f"  {name:<10} {item['score']:>6}/100")
    if result["violations"]:
        print("violations:")
        for v in result["violations"]:
            print(f"  - [{v['code']}] {v['message']}")
    else:
        print("violations: none")
    if result["bridge_prompt"]:
        print("\nbridge keyframe prompt (EN):")
        print(result["bridge_prompt"])


def main(argv=None):
    parser = argparse.ArgumentParser(description="Keyframe continuity director")
    sub = parser.add_subparsers(dest="command")
    p_check = sub.add_parser("check", help="check continuity between two keyframes")
    p_check.add_argument("frame_a")
    p_check.add_argument("frame_b")
    p_check.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    if args.command != "check":
        parser.print_help()
        return 1

    try:
        result = check_pair(args.frame_a, args.frame_b)
    except InputError as exc:
        if args.as_json:
            print(json.dumps({"error": exc.code, "message": exc.message,
                              "verdict": "reject", "exit_code": 1},
                             ensure_ascii=False, indent=2))
        else:
            print(f"error [{exc.code}]: {exc.message}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_human(result)
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
