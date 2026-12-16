#!/usr/bin/env python3
"""fingerprint.py — 루루 크루 캐릭터 정체성 지문 추출기 (디자인·영상부)

62명 모델 시트에서 정면 컷아웃(extract_lib.extract_front)을 추출하고,
캐릭터 시트 텍스트와 결합해 정체성 지문 registry.json 을 만든다.

지문 구성
  - hair_lab / hair_clusters : 정면 뷰 상단 머리 영역 색상 클러스터 (CIELAB)
  - eye_lab                  : 얼굴 영역에서 추정한 눈 색상 (CIELAB, 신뢰도 포함)
  - outfit_clusters          : 의상 주요 색상 클러스터 (CIELAB 중심 + 비중)
  - hist_*                   : 영역별(머리/상체/하체/전체) HSV+무채색 히스토그램
  - aspect / row_profile     : 실루엣 종횡비와 행별 너비 프로파일
  - ear_signal / tail_signal : 종족 특징(귀·꼬리) 형태 신호 0~1
  - species_keywords         : 캐릭터 시트 텍스트에서 추출한 종족 특징 키워드
  - hair_keyword / eye_keyword: 시트 텍스트의 머리·눈 색상 서술

사용법:
  python3 fingerprint.py --build            # registry.json 생성
  python3 fingerprint.py --build --out registry.json
  python3 fingerprint.py --show bibi        # 한 명의 지문 요약 출력
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

HERE = Path(__file__).resolve().parent
PARTY = Path.home() / "workspace" / "party"
IMG_DIR = PARTY / "characters" / "images"
SHEET_DIR = PARTY / "characters"
sys.path.insert(0, str(PARTY))

# 임무 목록 61 stem + 단우(danwoo, 시트·이미지 존재) = 62명. 시트 등장 순서.
STEMS = (
    "ruan luca theo raon daon seon jion gaon hangyeol yuna doyun seoa "
    "miro jaein siu yeonwoo hajun danwoo junseo ian hyunwoo jiho "
    "bibi luna haneul minseo jimin chaewon donghyun sua geonwoo yerin "
    "haeon onyu jia taemin soyul daeun junhyuk arin gyeongmin hyewon "
    "lira gayul seonwoo haerin jeongmin bomi sihyun narae woojin dasom "
    "sora yujeong minjae seoyeon junyoung gangmin hyeonseo dohyun nayun jaemin"
).split()

SHEET_FILES = [
    "01-command-info.md", "02-code-beastfolk.md", "03-design-elf.md",
    "04-records-sage.md", "05-music-spirit.md", "06-ops-dwarf.md",
]
DEPT_BY_SHEET = {
    "01-command-info.md": ("지휘부·정보탐색부", "인간"),
    "02-code-beastfolk.md": ("코드 작성부", "수인족"),
    "03-design-elf.md": ("디자인·영상부", "엘프족"),
    "04-records-sage.md": ("기록·문서부", "현자족"),
    "05-music-spirit.md": ("음악·콘텐츠부", "정령족"),
    "06-ops-dwarf.md": ("운영·지원부", "드워프족"),
}

SPECIES_KEYWORDS = [
    "고양이 귀", "곰 귀", "토끼 귀", "올빼미 귀", "너구리 귀", "호랑이 귀",
    "늑대 귀", "동물 귀", "뾰족한 귀", "뾰족 귀", "긴 귀", "엘프 귀",
    "귀 장식", "귀걸이", "꼬리", "날개", "뿔", "지느러미", "깃털",
    "수염", "송곳니", "발톱", "별 지팡이", "구 모양 별",
]
COLOR_WORDS_KO = [
    "남색", "은발", "은백색", "은청색", "백금발", "금발", "흑발", "검은색",
    "갈색", "밤색", "주황", "분홍", "청록색", "라벤더색", "보라색", "자주빛",
    "하늘색", "민트그린", "회색", "은보라색", "회갈색", "짙은 보라색",
    "남청색", "회청색", "금빛", "금색", "녹색", "호박색", "붉은", "파란",
    "에메랄드", "자수정", "루비색", "은색", "청록", "황금색", "푸른색",
    "검정", "흰색", "백금색", "연청색", "분홍색",
]


# ---------------------------------------------------------------- 색상 변환
def rgb_to_lab(rgb):
    """rgb: (...,3) float 0~255 -> CIELAB (D65)"""
    rgb = np.asarray(rgb, dtype=np.float64) / 255.0
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = lin @ m.T
    white = np.array([0.95047, 1.0, 1.08883])
    t = xyz / white
    f = np.where(t > 0.008856, np.cbrt(t), 7.787 * t + 16 / 116)
    L = 116 * f[..., 1] - 16
    a = 500 * (f[..., 0] - f[..., 1])
    b = 200 * (f[..., 1] - f[..., 2])
    return np.stack([L, a, b], axis=-1)


def rgb_to_hsv(rgb):
    """rgb: (...,3) float 0~255 -> H(0~360), S(0~1), V(0~1)"""
    rgb = np.asarray(rgb, dtype=np.float64) / 255.0
    mx = rgb.max(axis=-1)
    mn = rgb.min(axis=-1)
    diff = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    h = np.zeros_like(mx)
    nz = diff > 1e-9
    idx = nz & (mx == r)
    h[idx] = (60 * ((g[idx] - b[idx]) / diff[idx]) + 360) % 360
    idx = nz & (mx == g)
    h[idx] = 60 * ((b[idx] - r[idx]) / diff[idx]) + 120
    idx = nz & (mx == b)
    h[idx] = 60 * ((r[idx] - g[idx]) / diff[idx]) + 240
    s = np.where(mx > 1e-9, diff / np.maximum(mx, 1e-9), 0.0)
    return np.stack([h, s, mx], axis=-1)


def lab_dist(a, b):
    return float(np.linalg.norm(np.asarray(a, dtype=float) - np.asarray(b, dtype=float)))


def color_hist(rgb_pixels):
    """HSV 색상 12빈 + 무채색 3빈(검정/회색/흰색) = 15빈 정규화 히스토그램."""
    if len(rgb_pixels) == 0:
        return [0.0] * 15
    hsv = rgb_to_hsv(rgb_pixels.astype(np.float64))
    h, s, v = hsv[:, 0], hsv[:, 1], hsv[:, 2]
    hist = np.zeros(15)
    chromatic = (s > 0.18) & (v > 0.12)
    bins = (h[chromatic] // 30).astype(int) % 12
    np.add.at(hist, bins, 1)
    ach = ~chromatic
    hist[12] = np.sum(ach & (v <= 0.25))
    hist[13] = np.sum(ach & (v > 0.25) & (v <= 0.75))
    hist[14] = np.sum(ach & (v > 0.75))
    total = hist.sum()
    return (hist / total).tolist() if total > 0 else [0.0] * 15


def kmeans_lab(rgb_pixels, k=5, iters=25, seed=7, max_pts=6000):
    """결정적 k-means (Lab 공간). 중심+비중 반환."""
    if len(rgb_pixels) == 0:
        return []
    rng = np.random.default_rng(seed)
    pts = rgb_pixels
    if len(pts) > max_pts:
        pts = pts[rng.choice(len(pts), max_pts, replace=False)]
    lab = rgb_to_lab(pts.astype(np.float64))
    k = min(k, len(lab))
    # 분위수 기반 결정적 초기화
    order = np.argsort(lab[:, 0] + lab[:, 1] * 0.3)
    centers = lab[order[np.linspace(0, len(lab) - 1, k).astype(int)]].copy()
    labels = np.zeros(len(lab), dtype=int)
    for _ in range(iters):
        d = ((lab[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)
        new = d.argmin(axis=1)
        if np.array_equal(new, labels):
            break
        labels = new
        for j in range(k):
            if np.any(labels == j):
                centers[j] = lab[labels == j].mean(axis=0)
    out = []
    for j in range(k):
        w = float(np.mean(labels == j))
        if w > 0.01:
            out.append({"lab": [round(float(x), 2) for x in centers[j]],
                        "weight": round(w, 4)})
    out.sort(key=lambda c: -c["weight"])
    return out


# ---------------------------------------------------------------- 이미지 전처리
def foreground_mask(im_rgba):
    arr = np.asarray(im_rgba)
    if arr.shape[2] == 4:
        return arr[:, :, 3] > 40
    return arr[:, :, :3].min(axis=2) < 235


def sheet_front(im_rgb):
    """모델 시트 이미지에서 정면 뷰를 분리한다 (extract_lib 로직의 경로 독립판)."""
    im = im_rgb.convert("RGB")
    w, h = im.size
    arr = np.asarray(im).astype(np.int16)
    top = int(h * 0.70)
    region = arr[:top]
    nonwhite = region.min(axis=2) < 235
    lab, n = ndimage.label(nonwhite)
    if n == 0:
        return None
    objs = ndimage.find_objects(lab)
    comps = []
    region_area = top * w
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        area = int((lab[sl] == i).sum())
        if area < region_area * 0.001:
            continue
        y0, y1 = sl[0].start, sl[0].stop
        x0, x1 = sl[1].start, sl[1].stop
        comps.append({"id": i, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                      "area": area, "h": y1 - y0, "cx": (x0 + x1) / 2})
    tall = [c for c in comps if c["h"] > top * 0.40]
    if len(tall) < 2:
        return None  # 시트가 아님
    front = min(tall, key=lambda c: abs(c["cx"] - w * 0.17))
    members = [c for c in comps
               if front["x0"] - w * 0.03 <= c["cx"] <= front["x1"] + w * 0.03
               and c["cx"] < w * 0.40]
    if front not in members:
        members.append(front)
    member_ids = {c["id"] for c in members}
    other_ids = [c["id"] for c in comps if c["id"] not in member_ids]
    split_x = None
    if front["x1"] - front["x0"] > w * 0.40:
        mask = (lab[:, front["x0"]:front["x1"] + 1] == front["id"])
        colsum = mask.sum(axis=0)
        zlo = max(0, int(w * 0.30) - front["x0"])
        zhi = min(len(colsum) - 1, int(w * 0.44) - front["x0"])
        if zhi > zlo:
            split_x = front["x0"] + zlo + int(np.argmin(colsum[zlo:zhi + 1]))
    pad = 8
    x0 = max(0, min(c["x0"] for c in members) - pad)
    x1 = min(w - 1, max(c["x1"] for c in members) + pad)
    y0 = max(0, min(c["y0"] for c in members) - pad)
    y1 = min(top - 1, max(c["y1"] for c in members) + pad)
    if split_x is not None:
        x1 = min(x1, split_x)
    crop = im.crop((x0, y0, x1 + 1, y1 + 1))
    carr = np.asarray(crop).astype(np.int16)
    near_white = carr.min(axis=2) > 232
    lab2, _ = ndimage.label(near_white)
    border = set(np.unique(np.concatenate([
        lab2[0, :], lab2[-1, :], lab2[:, 0], lab2[:, -1]]))) - {0}
    bg = np.isin(lab2, list(border)) if border else np.zeros(near_white.shape, bool)
    alpha = np.where(bg, 0, 255).astype(np.uint8)
    region_lab = lab[y0:y1 + 1, x0:x1 + 1]
    if other_ids:
        alpha = np.where(np.isin(region_lab, other_ids), 0, alpha).astype(np.uint8)
    if split_x is not None:
        cut = split_x - x0
        if 0 < cut < alpha.shape[1]:
            alpha[:, cut:] = 0
    alab, an = ndimage.label(alpha > 0)
    if an > 1:
        sizes = ndimage.sum(alpha > 0, alab, range(1, an + 1))
        keep = [i + 1 for i, s in enumerate(sizes) if s >= 0.02 * sizes.max()]
        alpha = np.where(np.isin(alab, keep), alpha, 0).astype(np.uint8)
    alpha_im = Image.fromarray(alpha).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.0))
    out = crop.convert("RGBA")
    out.putalpha(alpha_im)
    bb = out.getbbox()
    return out.crop(bb) if bb else None


def to_cutout(im):
    """임의 입력 이미지를 RGBA 컷아웃으로 정규화한다.
    - 알파 있는 이미지: 그대로 사용
    - 모델 시트(흰 배경+다중 전신 뷰): 정면 뷰 분리
    - 흰 배경 단일 이미지: 근백색 배경 제거
    - 그 외: 테두리 색상과 먼 픽셀을 전경으로 추정
    """
    if im.mode == "RGBA" and np.asarray(im)[:, :, 3].min() < 250:
        bb = im.getbbox()
        return im.crop(bb) if bb else im
    rgb = im.convert("RGB")
    front = sheet_front(rgb)
    if front is not None:
        return front
    arr = np.asarray(rgb).astype(np.int16)
    border = np.concatenate([arr[0], arr[-1], arr[:, 0], arr[:, -1]])
    border_med = np.median(border, axis=0)
    dist = np.abs(arr - border_med).max(axis=2)
    if border_med.min() > 225:  # 흰 배경
        fg = arr.min(axis=2) < 235
    else:
        fg = dist > 28
    lab, n = ndimage.label(fg)
    if n == 0:
        out = rgb.convert("RGBA")
        return out
    sizes = ndimage.sum(fg, lab, range(1, n + 1))
    keep = [i + 1 for i, s in enumerate(sizes) if s >= 0.02 * sizes.max()]
    fg = np.isin(lab, keep)
    alpha = np.where(fg, 255, 0).astype(np.uint8)
    alpha_im = Image.fromarray(alpha).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(1.0))
    out = rgb.convert("RGBA")
    out.putalpha(alpha_im)
    bb = out.getbbox()
    return out.crop(bb) if bb else out


# ---------------------------------------------------------------- 특징 추출
def _skin_mask(rgb):
    hsv = rgb_to_hsv(rgb.astype(np.float64))
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    return (h >= 5) & (h <= 45) & (s < 0.42) & (v > 0.72)


def extract_features(cutout):
    """RGBA 컷아웃에서 정체성 특징을 추출한다. 게이트와 레지스트리가 공유."""
    im = cutout.convert("RGBA")
    w, h = im.size
    arr = np.asarray(im)
    rgb = arr[:, :, :3].astype(np.float64)
    mask = arr[:, :, 3] > 40
    if mask.sum() < 100:
        raise ValueError("전경 픽셀이 너무 적음")
    ys, xs = np.where(mask)
    y0, y1, x0, x1 = ys.min(), ys.max(), xs.min(), xs.max()
    bh, bw = y1 - y0 + 1, x1 - x0 + 1
    sub_rgb = rgb[y0:y1 + 1, x0:x1 + 1]
    sub_mask = mask[y0:y1 + 1, x0:x1 + 1]

    def band_pixels(f0, f1, exclude_skin=False):
        r0, r1 = int(bh * f0), max(int(bh * f1), int(bh * f0) + 1)
        m = sub_mask[r0:r1]
        px = sub_rgb[r0:r1][m]
        if exclude_skin and len(px):
            px = px[~_skin_mask(px)]
        return px

    # 머리: 상단 0~16% (피부 제외) 색상 클러스터
    hair_px = band_pixels(0.0, 0.16, exclude_skin=True)
    if len(hair_px) < 50:
        hair_px = band_pixels(0.0, 0.16)
    hair_clusters = kmeans_lab(hair_px, k=3)
    hair_lab = hair_clusters[0]["lab"] if hair_clusters else [50, 0, 0]

    # 눈: 얼굴 영역(세로 5~20%, 머리 중심 가로 ±22%)의 유채색·어두운 픽셀
    top_band = sub_mask[:max(int(bh * 0.16), 1)]
    cols = np.where(top_band.any(axis=0))[0]
    head_cx = (cols.min() + cols.max()) / 2 if len(cols) else bw / 2
    head_w = (cols.max() - cols.min() + 1) if len(cols) else bw
    fr0, fr1 = int(bh * 0.05), int(bh * 0.20)
    fc0 = int(max(head_cx - head_w * 0.30, 0))
    fc1 = int(min(head_cx + head_w * 0.30, bw))
    face_rgb = sub_rgb[fr0:fr1, fc0:fc1]
    face_m = sub_mask[fr0:fr1, fc0:fc1]
    eye_lab, eye_conf = None, 0.0
    if face_m.sum() > 50:
        px = face_rgb[face_m]
        hsv = rgb_to_hsv(px)
        cand = px[(hsv[:, 1] > 0.45) & (hsv[:, 2] > 0.15) & (hsv[:, 2] < 0.85)]
        if len(cand) >= 8:
            cand_lab = rgb_to_lab(cand)
            hair_arr = np.array(hair_lab)
            keep = np.linalg.norm(cand_lab - hair_arr, axis=1) > 18
            if keep.sum() >= 5:
                eye_lab = [round(float(x), 2) for x in np.median(cand_lab[keep], axis=0)]
                eye_conf = round(min(1.0, float(keep.sum()) / 60.0), 3)

    # 의상: 세로 25% 이하 전경
    outfit_px = band_pixels(0.25, 1.0)
    outfit_clusters = kmeans_lab(outfit_px, k=5)

    # 실루엣: 종횡비 + 행 너비 프로파일(24구간) + 열 점유 프로파일(12구간)
    aspect = bw / bh
    row_w = sub_mask.sum(axis=1).astype(float)
    profile = []
    for i in range(24):
        seg = row_w[int(bh * i / 24):int(bh * (i + 1) / 24)]
        profile.append(round(float(seg.max() / bw), 4) if len(seg) else 0.0)
    col_h = sub_mask.sum(axis=0).astype(float)
    col_profile = []
    for i in range(12):
        seg = col_h[int(bw * i / 12):int(bw * (i + 1) / 12)]
        col_profile.append(round(float(seg.max() / bh), 4) if len(seg) else 0.0)

    # 종족 신호 — 귀: 세 가지 하위 신호의 결합
    #  (a) spike: 귀 높이대(6~15%) 최대 너비 / 정수리대(1~5%) 너비 — 엘프 귀의 옆 돌출
    #  (b) top_gap: 최상단(0~10%) 열 점유에서 분리된 덩어리(귀 2개) 존재 — 수인 귀
    #  (c) lateral: 정수리 코어 밖으로 나간 6~16% 대역 질량 비율
    def band_width(f0, f1):
        seg = sub_mask[int(bh * f0):max(int(bh * f1), int(bh * f0) + 1)]
        cols_any = np.where(seg.any(axis=0))[0]
        return (cols_any.max() - cols_any.min() + 1) if len(cols_any) else 0

    def band_xrange(f0, f1):
        seg = sub_mask[int(bh * f0):max(int(bh * f1), int(bh * f0) + 1)]
        cols_any = np.where(seg.any(axis=0))[0]
        if len(cols_any) == 0:
            return 0, bw - 1
        return int(cols_any.min()), int(cols_any.max())

    crown_w = max(band_width(0.01, 0.05), 1)
    spike_w = band_width(0.06, 0.15)
    spike = float(np.clip((spike_w / crown_w - 1.12) * 1.6, 0, 1))

    top_zone = sub_mask[:max(int(bh * 0.10), 1)]
    col_occ = top_zone.mean(axis=0)
    occ_cols = col_occ > 0.08
    # 분리 덩어리 수 (빈 열 1% 이상으로 갈라진 경우)
    groups = 0
    run = 0
    gap = 0
    min_gap = max(int(bw * 0.015), 2)
    for v in occ_cols:
        if v:
            if run == 0 and (groups == 0 or gap >= min_gap):
                groups += 1
            run += 1
            gap = 0
        else:
            if run > 0:
                gap += 1
            run = 0
    top_fill = float(top_zone.mean())
    top_width_frac = float(occ_cols.mean())
    fill_ratio = top_fill / max(top_width_frac, 1e-6)
    gap_signal = float(np.clip((groups - 1) * 0.55 + (0.55 - fill_ratio) * 0.9, 0, 1)) \
        if groups >= 2 else float(np.clip((0.40 - fill_ratio) * 0.7, 0, 1))

    cx0, cx1 = band_xrange(0.01, 0.06)
    core_w = max(cx1 - cx0 + 1, 1)
    lat_zone = sub_mask[int(bh * 0.06):max(int(bh * 0.16), int(bh * 0.06) + 1)]
    lcols = np.arange(bw)[None, :]
    lateral = lat_zone & ((lcols < cx0 - core_w * 0.06) | (lcols > cx1 + core_w * 0.06))
    lat_frac = float(lateral.sum() / max(lat_zone.sum(), 1))
    lateral_signal = float(np.clip(lat_frac * 3.2, 0, 1))

    # (d) row_groups: 최상단 행마다 분리된 열 덩어리(귀 2개)가 있는 행 비율
    top_rows = sub_mask[:max(int(bh * 0.09), 1)]
    min_gap_px = max(int(bw * 0.02), 3)
    multi = 0
    valid = 0
    for row in top_rows:
        idx = np.where(row)[0]
        if len(idx) < 5:
            continue
        valid += 1
        gaps = np.diff(idx)
        if np.any(gaps > min_gap_px):
            multi += 1
    row_group_frac = multi / valid if valid else 0.0
    row_group_signal = float(np.clip(row_group_frac * 1.7, 0, 1))

    ear_signal = float(np.clip(0.34 * spike + 0.22 * gap_signal + 0.19 * lateral_signal
                               + 0.34 * row_group_signal, 0, 1))

    # 꼬리: 하단 측면(50~88%) 너비가 몸통 너비(32~45%)를 넘는 정도
    torso_w = max(band_width(0.32, 0.45), 1)
    tail_w = band_width(0.50, 0.88)
    tail_zone = sub_mask[int(bh * 0.50):int(bh * 0.88)]
    torso_cols = np.where(sub_mask[int(bh * 0.32):int(bh * 0.45)].any(axis=0))[0]
    torso_cx = (torso_cols.min() + torso_cols.max()) / 2 if len(torso_cols) else bw / 2
    tcols = np.arange(bw)[None, :]
    tlat = tail_zone & (np.abs(tcols - torso_cx) > torso_w * 0.55)
    tail_lat_frac = float(tlat.sum() / max(tail_zone.sum(), 1))
    tail_signal = float(np.clip((tail_w / torso_w - 1.05) * 0.9 + tail_lat_frac * 1.8, 0, 1))

    # 내부 구멍(가림 의심): 테두리에서 닿지 않는 배경 비율
    bg = ~sub_mask
    lab_bg, _ = ndimage.label(bg)
    border_ids = set(np.unique(np.concatenate([
        lab_bg[0, :], lab_bg[-1, :], lab_bg[:, 0], lab_bg[:, -1]]))) - {0}
    hole = bg & ~np.isin(lab_bg, list(border_ids)) if border_ids else np.zeros_like(bg)
    hole_ratio = float(hole.sum() / max(bh * bw, 1))

    # 공간 격자 색상: 4행 x 3열 셀별 히스토그램 (소품·머리 길이·의상 배치 변별)
    grid = []
    for gi in range(4):
        for gj in range(3):
            r0, r1 = int(bh * gi / 4), int(bh * (gi + 1) / 4)
            c0, c1 = int(bw * gj / 3), int(bw * (gj + 1) / 3)
            cell_m = sub_mask[r0:r1, c0:c1]
            cell_px = sub_rgb[r0:r1, c0:c1][cell_m]
            if len(cell_px) < max(bh * bw * 0.002, 20):
                grid.append([0.0] * 15)
            else:
                grid.append([round(x, 4) for x in color_hist(cell_px)])

    return {
        "grid_hist": grid,
        "aspect": round(float(aspect), 4),
        "row_profile": profile,
        "col_profile": col_profile,
        "hair_lab": hair_lab,
        "hair_clusters": hair_clusters,
        "eye_lab": eye_lab,
        "eye_conf": eye_conf,
        "outfit_clusters": outfit_clusters,
        "hist_head": [round(x, 4) for x in color_hist(band_pixels(0.0, 0.25))],
        "hist_torso": [round(x, 4) for x in color_hist(band_pixels(0.25, 0.65))],
        "hist_legs": [round(x, 4) for x in color_hist(band_pixels(0.65, 1.0))],
        "hist_full": [round(x, 4) for x in color_hist(band_pixels(0.0, 1.0))],
        "ear_signal": round(ear_signal, 4),
        "tail_signal": round(tail_signal, 4),
        "hole_ratio": round(hole_ratio, 4),
        "fg_height": int(bh),
        "fg_width": int(bw),
        "fg_coverage": round(float(sub_mask.mean()), 4),
    }


# ---------------------------------------------------------------- 시트 텍스트 파싱
def parse_sheets():
    """캐릭터 시트에서 이름·외형·종족 키워드를 순서대로 추출한다."""
    entries = []
    for fname in SHEET_FILES:
        text = (SHEET_DIR / fname).read_text(encoding="utf-8")
        dept, species = DEPT_BY_SHEET[fname]
        blocks = re.split(r"\n## ", text)
        for block in blocks[1:]:
            head = block.split("\n", 1)[0].strip()
            if "가이드" in head or "스타일" in head:
                continue
            name_ko = head.split("(")[0].strip()
            appear = ""
            m = re.search(r"- 외형:\s*(.+)", block)
            if m:
                appear = m.group(1).strip()
            sp = species
            m2 = re.search(r"- 종족:\s*(.+)", block)
            if m2:
                sp = m2.group(1).strip()
            if name_ko == "루카":
                sp = "정령족 (별 정령)"
            keywords = [k for k in SPECIES_KEYWORDS if k in block]
            # 색상어 뒤 10자 안에 머리/눈이 오는 경우만 해당 부위 색상으로 간주
            # (예: "남색 머리를", "은백색 긴 웨이브 머리", "금빛 눈", "보라색 눈")
            hair_kw = ""
            eye_kw = ""
            best_hair_d = 99
            best_eye_d = 99
            for cw in COLOR_WORDS_KO:
                for mm in re.finditer(re.escape(cw), appear):
                    after = appear[mm.end():mm.end() + 12]
                    mh = re.search(r"머리|발", after)
                    if mh and mh.start() < best_hair_d:
                        hair_kw, best_hair_d = cw, mh.start()
                    me = re.search(r"눈", after)
                    if me and me.start() < best_eye_d:
                        eye_kw, best_eye_d = cw, me.start()
            if not hair_kw:
                m3 = re.search(r"([가-힣]+발)", appear)
                if m3:
                    hair_kw = m3.group(1)
            entries.append({
                "name_ko": name_ko, "dept": dept, "species": sp,
                "appearance": appear[:300], "species_keywords": keywords,
                "hair_keyword": hair_kw, "eye_keyword": eye_kw,
            })
    return entries


# ---------------------------------------------------------------- 레지스트리 구축
def build_registry(out_path):
    from extract_lib import extract_front
    sheets = parse_sheets()
    if len(sheets) != len(STEMS):
        print(f"[경고] 시트 캐릭터 {len(sheets)}명 vs stem {len(STEMS)}개 — 순서 매핑 점검 필요",
              file=sys.stderr)
    registry = {"version": 1, "characters": {}}
    for stem, sheet in zip(STEMS, sheets):
        path = IMG_DIR / f"{stem}-model-sheet.webp"
        if not path.exists():
            print(f"[누락] {stem}: {path}", file=sys.stderr)
            continue
        cutout = extract_front(stem)
        feats = extract_features(cutout)
        registry["characters"][stem] = {
            "stem": stem,
            "name_ko": sheet["name_ko"],
            "dept": sheet["dept"],
            "species": sheet["species"],
            "appearance": sheet["appearance"],
            "species_keywords": sheet["species_keywords"],
            "hair_keyword": sheet["hair_keyword"],
            "eye_keyword": sheet["eye_keyword"],
            "source_image": str(path),
            "features": feats,
        }
        print(f"[등록] {stem:12s} {sheet['name_ko']:4s} hairLab={feats['hair_lab']} "
              f"ear={feats['ear_signal']:.2f} tail={feats['tail_signal']:.2f} "
              f"aspect={feats['aspect']:.2f}")
    Path(out_path).write_text(json.dumps(registry, ensure_ascii=False, indent=1),
                               encoding="utf-8")
    print(f"\nregistry 저장: {out_path} ({len(registry['characters'])}명)")
    return registry


def load_registry(path=None):
    p = Path(path) if path else HERE / "registry.json"
    if not p.exists():
        raise FileNotFoundError(f"registry.json 없음: {p} — 먼저 fingerprint.py --build 실행")
    return json.loads(p.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser(description="캐릭터 정체성 지문 추출기")
    ap.add_argument("--build", action="store_true", help="registry.json 생성")
    ap.add_argument("--out", default=str(HERE / "registry.json"))
    ap.add_argument("--show", metavar="STEM", help="한 명의 지문 요약")
    args = ap.parse_args()
    if args.build:
        build_registry(args.out)
    elif args.show:
        reg = load_registry()
        c = reg["characters"].get(args.show)
        if not c:
            print(f"없는 캐릭터: {args.show}")
            return 1
        print(json.dumps(c, ensure_ascii=False, indent=1))
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
