#!/usr/bin/env python3
"""강화 검수 프로토콜: 변수 10종 복합 검사.

변수 10종을 하나의 복합 문제로 묶어 한 번에 전부 통과해야 완료로 판정한다.
하나라도 실패하면 기능을 강화한 뒤 전체를 재검사한다.

사용법: python3 test_composite.py [--round N]
결과는 test_artifacts/round<N>.json 에 저장된다. 종료 코드 0 = 10/10 통과.
"""

import argparse
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance

HERE = os.path.dirname(os.path.abspath(__file__))
ART = os.path.join(HERE, "test_artifacts")
SHEETS = os.path.expanduser("~/workspace/party/characters/images")
BASE_SHEET = os.path.join(SHEETS, "bibi-model-sheet.webp")


def run_check(a, b):
    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "continuity.py"), "check", a, b, "--json"],
        capture_output=True, text=True)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = {"parse_error": proc.stdout, "stderr": proc.stderr}
    return proc.returncode, data


def codes(data):
    return {v.get("code") for v in data.get("violations", [])}


def make_scene(path, cx=0.5, cy=0.5, bg=(135, 200, 235), prop=(220, 40, 40),
               outfit=(60, 90, 200)):
    """합성 장면: 배경 + 캐릭터(머리·몸통) + 소품(원·모자). 위치·색상을 정밀 제어한다."""
    W = H = 512
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    # 배경 질감 (하늘 그라데이션 대용 가로 띠)
    for y in range(0, H, 64):
        d.rectangle([0, y, W, y + 8], fill=tuple(max(0, c - 25) for c in bg))
    x, y = cx * W, cy * H
    # 몸통
    d.rectangle([x - 45, y - 10, x + 45, y + 80], fill=outfit)
    # 머리
    d.ellipse([x - 35, y - 80, x + 35, y - 10], fill=(250, 215, 180))
    # 모자 (소품과 같은 색)
    d.rectangle([x - 42, y - 92, x + 42, y - 72], fill=prop)
    # 소품: 손에 든 큰 원
    d.ellipse([x + 55, y + 5, x + 145, y + 95], fill=prop)
    img.save(path)
    return path


def build_fixtures():
    os.makedirs(ART, exist_ok=True)
    fx = {}
    base = Image.open(BASE_SHEET).convert("RGB")
    fx["base"] = BASE_SHEET

    # V1 동일 쌍: 복사본
    p = os.path.join(ART, "v1_same.webp")
    base.save(p)
    fx["v1"] = p

    # V2 배경 교체: 흰 배경(>240) 픽셀을 파랑으로 교체
    arr = np.asarray(base).astype(np.int16)
    white = (arr[:, :, 0] > 240) & (arr[:, :, 1] > 240) & (arr[:, :, 2] > 240)
    arr[white] = [40, 80, 185]
    p = os.path.join(ART, "v2_bg_swap.webp")
    Image.fromarray(arr.astype(np.uint8)).save(p)
    fx["v2"] = p

    # V3 조명 급변: 따뜻한 색온도 시프트 + 밝기 상승
    arr = np.asarray(base).astype(np.float64)
    arr[:, :, 0] *= 1.18
    arr[:, :, 1] *= 1.05
    arr[:, :, 2] *= 0.42
    p = os.path.join(ART, "v3_lighting.webp")
    Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).save(p)
    fx["v3"] = p

    # V4 좌우 반전
    p = os.path.join(ART, "v4_flip.webp")
    base.transpose(Image.FLIP_LEFT_RIGHT).save(p)
    fx["v4"] = p

    # V5 위치 급이동 (대각선: 축 반전과 구분)
    fx["v5a"] = make_scene(os.path.join(ART, "v5_pos_a.png"), cx=0.30, cy=0.40)
    fx["v5b"] = make_scene(os.path.join(ART, "v5_pos_b.png"), cx=0.66, cy=0.645)

    # V6 소품 색상 변경 (빨강 -> 파랑)
    fx["v6a"] = make_scene(os.path.join(ART, "v6_prop_a.png"), prop=(220, 40, 40))
    fx["v6b"] = make_scene(os.path.join(ART, "v6_prop_b.png"), prop=(40, 60, 220),
                           outfit=(60, 160, 90))

    # V7 깨진 파일
    p = os.path.join(ART, "v7_broken.webp")
    with open(p, "wb") as f:
        f.write(b"NOT-A-REAL-IMAGE" * 64)
    fx["v7"] = p

    # V8 없는 파일 (경로만)
    fx["v8"] = os.path.join(ART, "v8_does_not_exist.webp")

    # V9 해상도 차이: 25% 축소본
    w, h = base.size
    p = os.path.join(ART, "v9_small.webp")
    base.resize((max(8, w // 4), max(8, h // 4)), Image.LANCZOS).save(p)
    fx["v9"] = p

    # V10 정상 연속 쌍: 밝기 +4%, 6px 이동 (소폭 변화)
    shifted = Image.new("RGB", base.size, (255, 255, 255))
    shifted.paste(base, (6, 4))
    p = os.path.join(ART, "v10_normal.webp")
    ImageEnhance.Brightness(shifted).enhance(1.04).save(p)
    fx["v10"] = p
    return fx


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, default=1)
    args = parser.parse_args()
    fx = build_fixtures()
    results = []

    def record(vid, name, ok, detail):
        results.append({"id": vid, "name": name, "passed": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {vid} {name}: {detail}")

    # V1 동일 이미지 쌍 통과
    rc, d = run_check(fx["base"], fx["v1"])
    record("V1", "동일 이미지 쌍 통과", rc == 0 and d.get("score", 0) >= 95 and not d.get("violations"),
           f"score={d.get('score')} verdict={d.get('verdict')} rc={rc}")

    # V2 배경 교체 탐지
    rc, d = run_check(fx["base"], fx["v2"])
    record("V2", "배경 교체 탐지",
           "background_change" in codes(d) and d.get("score", 100) < 80 and bool(d.get("bridge_prompt")),
           f"score={d.get('score')} codes={sorted(c for c in codes(d) if c)} rc={rc}")

    # V3 조명 급변 탐지
    rc, d = run_check(fx["base"], fx["v3"])
    record("V3", "조명 급변 탐지",
           "lighting_shift" in codes(d) and d.get("score", 100) < 80 and bool(d.get("bridge_prompt")),
           f"score={d.get('score')} lighting={d.get('items', {}).get('lighting', {}).get('score')} rc={rc}")

    # V4 캐릭터 좌우 반전(180도 축) 탐지
    rc, d = run_check(fx["base"], fx["v4"])
    record("V4", "좌우 반전·180도 축 탐지",
           "axis_180_violation" in codes(d) and d.get("score", 100) < 60 and rc == 1
           and "180-degree" in (d.get("bridge_prompt") or ""),
           f"score={d.get('score')} axis={d.get('items', {}).get('axis', {})} rc={rc}")

    # V5 캐릭터 위치 급이동 탐지 (축 위반 오탐 없이)
    rc, d = run_check(fx["v5a"], fx["v5b"])
    record("V5", "위치 급이동 탐지",
           "position_jump" in codes(d) and d.get("score", 100) < 80
           and "axis_180_violation" not in codes(d) and bool(d.get("bridge_prompt")),
           f"score={d.get('score')} movement={d.get('items', {}).get('position', {}).get('movement')} "
           f"codes={sorted(c for c in codes(d) if c)} rc={rc}")

    # V6 소품 색상 변경 탐지
    rc, d = run_check(fx["v6a"], fx["v6b"])
    record("V6", "소품 색상 변경 탐지",
           bool(codes(d) & {"prop_color_change", "main_color_change"}) and d.get("score", 100) < 80
           and bool(d.get("bridge_prompt")),
           f"score={d.get('score')} colors={d.get('items', {}).get('colors', {}).get('score')} "
           f"codes={sorted(c for c in codes(d) if c)} rc={rc}")

    # V7 깨진 파일 처리
    rc, d = run_check(fx["base"], fx["v7"])
    record("V7", "깨진 파일 처리", rc == 1 and d.get("error") == "broken_file",
           f"error={d.get('error')} rc={rc}")

    # V8 없는 파일 처리
    rc, d = run_check(fx["base"], fx["v8"])
    record("V8", "없는 파일 처리", rc == 1 and d.get("error") == "missing_file",
           f"error={d.get('error')} rc={rc}")

    # V9 해상도 차이 쌍 처리
    rc, d = run_check(fx["base"], fx["v9"])
    record("V9", "해상도 차이 쌍 처리", rc == 0 and d.get("score", 0) >= 80,
           f"score={d.get('score')} verdict={d.get('verdict')} rc={rc}")

    # V10 정상 연속 쌍 무오탐 (소폭 변화)
    rc, d = run_check(fx["base"], fx["v10"])
    record("V10", "정상 연속 쌍 무오탐",
           rc == 0 and d.get("score", 0) >= 80 and not d.get("violations"),
           f"score={d.get('score')} violations={d.get('violations')} rc={rc}")

    passed = sum(1 for r in results if r["passed"])
    print(f"\nround {args.round}: {passed}/10 passed")
    out = os.path.join(ART, f"round{args.round}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"round": args.round, "passed": passed, "total": 10, "results": results},
                  f, ensure_ascii=False, indent=2)
    return 0 if passed == 10 else 1


if __name__ == "__main__":
    sys.exit(main())
