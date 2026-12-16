#!/usr/bin/env python3
"""test_composite.py — 정체성 잠금 강화 검수 프로토콜 (복합 문제)

변수 10종을 하나의 복합 문제로 묶어 한 번에 전부 걸러내야 통과한다.
하나라도 실패하면 기능을 강화하고 전체를 재검사한다.

변수:
  V1  본인 시트 통과            — 본인 모델 시트 3장 모두 85점 이상 통과
  V2  타 캐릭터 투입 반려       — 타 캐릭터 시트를 다른 이름으로 투입 시 반려
  V3  머리 색상 변경 탐지       — 머리 영역 색상 시프트 합성 시 통과 불가 + 머리 항목 하락
  V4  의상 색상 변경 탐지       — 의상 영역 색상 시프트 합성 시 통과 불가 + 의상 항목 하락
  V5  종족 특징 제거 탐지       — 귀 영역 마스킹 시 통과 불가 + 종족 항목 하락
  V6  깨진 파일                 — 손상 파일 투입 시 반려(크래시 없음)
  V7  없는 캐릭터 이름          — 레지스트리에 없는 stem 투입 시 반려
  V8  해상도 부족               — 전경 높이 90px 축소본 반려 + 해상도 플래그
  V9  부분 가림                 — 몸통 30% 가림 시 통과 불가 + 가림 플래그
  V10 정상 변형 무오탐          — 밝기·크기 변형은 통과, 시트 내 측면 뷰는 반려되지 않음

사용법: python3 test_composite.py [--round N]
종료 코드: 0 = 전 변수 통과, 1 = 실패 변수 존재
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance
from scipy import ndimage

HERE = Path(__file__).resolve().parent
ART = HERE / "test_artifacts"
IMG = Path.home() / "workspace" / "party" / "characters" / "images"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path.home() / "workspace" / "party"))
from extract_lib import extract_front  # noqa: E402
from fingerprint import rgb_to_hsv  # noqa: E402


def run_gate(image, stem):
    p = subprocess.run(
        [sys.executable, str(HERE / "identity_gate.py"), str(image), stem, "--json"],
        capture_output=True, text=True)
    try:
        r = json.loads(p.stdout)
    except Exception:
        r = {"verdict": "crash", "score": -1, "stdout": p.stdout, "stderr": p.stderr}
    r["_exit"] = p.returncode
    return r


def hsv_shift_zone(cutout, y0f, y1f, dh=170, min_s=0.55, skin_guard=True):
    """지정 세로 구간 전경 픽셀의 색상을 강하게 시프트한다(피부는 제외)."""
    arr = np.asarray(cutout).copy()
    h, w = arr.shape[:2]
    r0, r1 = int(h * y0f), int(h * y1f)
    zone = arr[r0:r1, :, :3].astype(np.float64)
    alpha = arr[r0:r1, :, 3] > 40
    hsv = rgb_to_hsv(zone)
    skin = (hsv[..., 0] >= 5) & (hsv[..., 0] <= 45) & (hsv[..., 1] < 0.42) & (hsv[..., 2] > 0.72)
    target = alpha & (~skin if skin_guard else True)
    hsv[..., 0] = np.where(target, (hsv[..., 0] + dh) % 360, hsv[..., 0])
    hsv[..., 1] = np.where(target, np.maximum(hsv[..., 1], min_s), hsv[..., 1])
    # HSV -> RGB
    hh = hsv[..., 0] / 60.0
    ss, vv = hsv[..., 1], hsv[..., 2]
    c = vv * ss
    x = c * (1 - np.abs(hh % 2 - 1))
    m = vv - c
    z = np.zeros_like(c)
    conds = [(hh < 1, (c, x, z)), (hh < 2, (x, c, z)), (hh < 3, (z, c, x)),
             (hh < 4, (z, x, c)), (hh < 5, (x, z, c)), (hh >= 5, (c, z, x))]
    rgb = np.zeros_like(zone)
    for cond, chans in conds:
        for i, ch in enumerate(chans):
            rgb[..., i] = np.where(cond, ch + m, rgb[..., i])
    arr[r0:r1, :, :3] = np.where(target[..., None], (rgb * 255).clip(0, 255), zone).astype(np.uint8)
    return Image.fromarray(arr)


def erase_ears(cutout):
    """정수리 코어 밖 상단 영역(귀)을 지운다."""
    arr = np.asarray(cutout).copy()
    mask = arr[:, :, 3] > 40
    h, w = mask.shape
    crown = mask[int(h * 0.01):int(h * 0.06)]
    cols = np.where(crown.any(axis=0))[0]
    cx0, cx1 = cols.min(), cols.max()
    core_w = cx1 - cx0 + 1
    zone_rows = slice(0, int(h * 0.17))
    cols_idx = np.arange(w)[None, :]
    erase = np.zeros_like(mask)
    erase[zone_rows] = mask[zone_rows] & (
        (cols_idx < cx0 - core_w * 0.05) | (cols_idx > cx1 + core_w * 0.05))
    arr[:, :, 3] = np.where(erase, 0, arr[:, :, 3])
    out = Image.fromarray(arr)
    return out.crop(out.getbbox())


def extract_nth_view(stem, nth=1):
    """모델 시트에서 nth 번째 전신 뷰(0=정면, 1=측면)를 분리한다."""
    im = Image.open(IMG / f"{stem}-model-sheet.webp").convert("RGB")
    w, h = im.size
    arr = np.asarray(im).astype(np.int16)
    top = int(h * 0.70)
    nonwhite = arr[:top].min(axis=2) < 235
    lab, n = ndimage.label(nonwhite)
    objs = ndimage.find_objects(lab)
    comps = []
    for i, sl in enumerate(objs, start=1):
        if sl is None:
            continue
        area = int((lab[sl] == i).sum())
        if area < top * w * 0.001:
            continue
        y0, y1 = sl[0].start, sl[0].stop
        x0, x1 = sl[1].start, sl[1].stop
        comps.append({"id": i, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
                      "area": area, "h": y1 - y0, "cx": (x0 + x1) / 2})
    tall = sorted([c for c in comps if c["h"] > top * 0.40], key=lambda c: c["cx"])
    if len(tall) <= nth:
        raise RuntimeError(f"{stem}: 전신 뷰 {len(tall)}개뿐")
    view = tall[nth]
    members = [c for c in comps
               if view["x0"] - w * 0.03 <= c["cx"] <= view["x1"] + w * 0.03
               and abs(c["cx"] - view["cx"]) < w * 0.18]
    if view not in members:
        members.append(view)
    member_ids = {c["id"] for c in members}
    other_ids = [c["id"] for c in comps if c["id"] not in member_ids]
    pad = 8
    x0 = max(0, min(c["x0"] for c in members) - pad)
    x1 = min(w - 1, max(c["x1"] for c in members) + pad)
    y0 = max(0, min(c["y0"] for c in members) - pad)
    y1 = min(top - 1, max(c["y1"] for c in members) + pad)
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
    out = crop.convert("RGBA")
    out.putalpha(Image.fromarray(alpha))
    return out.crop(out.getbbox())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    args = ap.parse_args()
    ART.mkdir(exist_ok=True)
    results = []

    def check(vid, name, ok, detail):
        results.append({"var": vid, "name": name, "pass": bool(ok), "detail": detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {vid} {name} — {detail}")

    # V1 본인 시트 통과
    details = []
    ok = True
    for stem in ["ruan", "bibi", "luca"]:
        r = run_gate(IMG / f"{stem}-model-sheet.webp", stem)
        details.append(f"{stem}={r['score']:.1f}(exit{r['_exit']})")
        ok = ok and r["verdict"] == "pass" and r["_exit"] == 0
    check("V1", "본인 시트 통과", ok, ", ".join(details))

    # V2 타 캐릭터 투입 반려
    details = []
    ok = True
    for img_stem, claim in [("bibi", "ruan"), ("luna", "bibi"), ("miro", "danwoo")]:
        r = run_gate(IMG / f"{img_stem}-model-sheet.webp", claim)
        details.append(f"{img_stem}→{claim}={r['score']:.1f}(exit{r['_exit']})")
        ok = ok and r["verdict"] == "reject" and r["_exit"] == 1
    check("V2", "타 캐릭터 투입 반려", ok, ", ".join(details))

    # 기준 컷아웃 준비
    bibi_cut = extract_front("bibi")
    ruan_cut = extract_front("ruan")

    # V3 머리 색상 변경 탐지
    shifted = hsv_shift_zone(bibi_cut, 0.0, 0.20, dh=170)
    p3 = ART / "v3_hair_shift_bibi.png"
    shifted.save(p3)
    r = run_gate(p3, "bibi")
    check("V3", "머리 색상 변경 탐지",
          r["verdict"] != "pass" and r["parts"].get("hair", 100) < 60,
          f"score={r['score']:.1f} hair={r['parts'].get('hair')} verdict={r['verdict']}")

    # V4 의상 색상 변경 탐지
    shifted4 = hsv_shift_zone(ruan_cut, 0.28, 1.0, dh=140)
    p4 = ART / "v4_outfit_shift_ruan.png"
    shifted4.save(p4)
    r = run_gate(p4, "ruan")
    check("V4", "의상 색상 변경 탐지",
          r["verdict"] != "pass" and r["parts"].get("outfit", 100) < 60,
          f"score={r['score']:.1f} outfit={r['parts'].get('outfit')} verdict={r['verdict']}")

    # V5 종족 특징 제거 탐지
    base = run_gate(IMG / "bibi-model-sheet.webp", "bibi")
    noears = erase_ears(bibi_cut)
    p5 = ART / "v5_noears_bibi.png"
    noears.save(p5)
    r = run_gate(p5, "bibi")
    drop = base["parts"]["species"] - r["parts"].get("species", 0)
    check("V5", "종족 특징 제거 탐지",
          r["verdict"] != "pass" and drop >= 20,
          f"score={r['score']:.1f} species {base['parts']['species']:.0f}→{r['parts'].get('species')} "
          f"(하락 {drop:.0f}) verdict={r['verdict']}")

    # V6 깨진 파일
    p6 = ART / "v6_broken.webp"
    p6.write_bytes(b"RIFF....WEBPVP8L garbage-not-an-image" * 8)
    r = run_gate(p6, "bibi")
    check("V6", "깨진 파일",
          r["verdict"] == "reject" and r["_exit"] == 1 and "broken_file" in r.get("flags", []),
          f"score={r['score']:.1f} flags={r.get('flags')} exit={r['_exit']}")

    # V7 없는 캐릭터 이름
    r = run_gate(IMG / "bibi-model-sheet.webp", "nonexistent_hero")
    check("V7", "없는 캐릭터 이름",
          r["verdict"] == "reject" and r["_exit"] == 1 and "unknown_stem" in r.get("flags", []),
          f"score={r['score']:.1f} flags={r.get('flags')} exit={r['_exit']}")

    # V8 해상도 부족
    small = ruan_cut.resize((max(int(ruan_cut.width * 90 / ruan_cut.height), 1), 90),
                            Image.LANCZOS)
    p8 = ART / "v8_lowres_ruan.png"
    small.save(p8)
    r = run_gate(p8, "ruan")
    check("V8", "해상도 부족",
          r["verdict"] == "reject" and "low_resolution" in r.get("flags", []),
          f"score={r['score']:.1f} flags={r.get('flags')} fg_h={r.get('candidate', {}).get('fg_height')}")

    # V9 부분 가림
    arr = np.asarray(ruan_cut).copy()
    h, w = arr.shape[:2]
    arr[int(h * 0.35):int(h * 0.65), int(w * 0.30):int(w * 0.70), 3] = 0
    occluded = Image.fromarray(arr)
    p9 = ART / "v9_occluded_ruan.png"
    occluded.save(p9)
    r = run_gate(p9, "ruan")
    check("V9", "부분 가림",
          r["verdict"] != "pass" and "occlusion_suspect" in r.get("flags", []),
          f"score={r['score']:.1f} flags={r.get('flags')} hole={r.get('candidate', {}).get('hole_ratio')}")

    # V10 정상 변형 무오탐
    bright = ImageEnhance.Brightness(bibi_cut).enhance(1.08)
    bright = bright.resize((int(bright.width * 0.85), int(bright.height * 0.85)), Image.LANCZOS)
    p10a = ART / "v10_bright_bibi.png"
    bright.save(p10a)
    ra = run_gate(p10a, "bibi")
    side = extract_nth_view("bibi", 1)
    p10b = ART / "v10_sideview_bibi.png"
    side.save(p10b)
    rb = run_gate(p10b, "bibi")
    check("V10", "정상 변형 무오탐",
          ra["verdict"] == "pass" and rb["verdict"] != "reject",
          f"밝기변형={ra['score']:.1f}({ra['verdict']}), 측면뷰={rb['score']:.1f}({rb['verdict']})")

    passed = sum(1 for x in results if x["pass"])
    print(f"\n=== {args.round}차 복합 검사: {passed}/10 통과 ===")
    for x in results:
        if not x["pass"]:
            print(f"  실패: {x['var']} {x['name']} — {x['detail']}")
    (ART / f"composite_round{args.round}.json").write_text(
        json.dumps({"round": args.round, "results": results}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    return 0 if passed == 10 else 1


if __name__ == "__main__":
    sys.exit(main())
