#!/usr/bin/env python3
"""test_composite.py — 스타일 게놈 랩 강화 검수 프로토콜 (복합 문제)

변수 10종을 하나의 복합 문제로 묶어 한 번에 전부 걸러내야 통과한다.
하나라도 실패하면 기능을 강화하고 전체를 재검사한다.

변수:
  V1  게놈 생성 정상          — 모델 시트 12장으로 게놈 생성, 핵심 필드 존재
  V2  동일 스타일 드리프트 낮음 — 게놈 표본 자산 드리프트 PASS(70점 이상)
  V3  색온도 변경 탐지         — 따뜻하게 변형한 자산의 색온도 이탈 탐지 + 점수 하락
  V4  팔레트 이탈 탐지         — 색상 회전 자산의 팔레트 이탈 탐지
  V5  명암 이탈 탐지           — 어둡게 변형한 자산의 밝기/히스토그램 이탈 탐지
  V6  이식 후 드리프트 감소     — 색온도 변형 자산 이식 후 점수 10점 이상 개선
  V7  표정 빈칸 목록 정확성     — 보유 4종/빈칸 8종, 프롬프트 발급, 없는 stem 반려
  V8  깨진 파일 처리           — 손상 파일 드리프트/빌드 시 크래시 없이 구조화 오류
  V9  빈 입력 처리             — 이미지 없음/전부 손상 시 명확한 오류 코드
  V10 게놈 버전 필드 검증      — schema·genome_version·created_at·sample_count 정합

사용법: python3 test_composite.py [--round N]
종료 코드: 0 = 전 변수 통과, 1 = 실패 변수 존재
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
ART = HERE / "test_artifacts"
IMG = Path.home() / "workspace" / "party" / "characters" / "images"
SCRIPT = HERE / "style_genome.py"
sys.path.insert(0, str(HERE))
from style_genome import hsv_to_rgb_arr, rgb_to_hsv_arr  # noqa: E402


def run_cli(*args):
    p = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
    try:
        data = json.loads(p.stdout)
    except Exception:
        data = {"_raw": p.stdout}
    data["_exit"] = p.returncode
    data["_stderr_tail"] = p.stderr[-400:]
    return data


def sheets(n=12):
    files = sorted(f for f in IMG.glob("*-model-sheet.webp") if "-v1" not in f.name)
    return files[:n]


def make_variants(base_path):
    ART.mkdir(parents=True, exist_ok=True)
    with Image.open(base_path) as im:
        arr = np.asarray(im.convert("RGB")).astype(np.float64)
    out = {}
    # V3: 색온도 따뜻하게 (R 강화, B 약화)
    warm = arr.copy()
    warm[..., 0] = np.clip(warm[..., 0] * 1.38 + 12, 0, 255)
    warm[..., 2] = np.clip(warm[..., 2] * 0.52, 0, 255)
    p = ART / "v3_warm.webp"
    Image.fromarray(warm.astype(np.uint8)).save(p, "WEBP", quality=92)
    out["warm"] = p
    # V4: 팔레트 이탈 (색상 160도 회전)
    hsv = rgb_to_hsv_arr(arr)
    hsv[..., 0] = (hsv[..., 0] + 160) % 360
    p = ART / "v4_hue_rotated.webp"
    Image.fromarray(hsv_to_rgb_arr(hsv).astype(np.uint8)).save(p, "WEBP", quality=92)
    out["hue"] = p
    # V5: 명암 이탈 (어둡게)
    dark = np.clip(arr * 0.42, 0, 255)
    p = ART / "v5_dark.webp"
    Image.fromarray(dark.astype(np.uint8)).save(p, "WEBP", quality=92)
    out["dark"] = p
    # V8: 깨진 파일
    p = ART / "v8_broken.webp"
    p.write_bytes(b"NOT-A-WEBP" * 64)
    out["broken"] = p
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    args = ap.parse_args()
    ART.mkdir(parents=True, exist_ok=True)
    results = {}

    def check(vid, name, ok, detail):
        results[vid] = {"name": name, "pass": bool(ok), "detail": detail}
        print(f"{vid} {'PASS' if ok else 'FAIL'}  {name} — {detail}")

    sample = sheets(12)
    genome_path = ART / "test_genome.json"
    build = run_cli("build", *[str(f) for f in sample], "-o", str(genome_path), "--json")

    # V1 게놈 생성 정상
    genome = {}
    if genome_path.exists():
        genome = json.loads(genome_path.read_text(encoding="utf-8"))
    v1_ok = (build["_exit"] == 0 and genome.get("sample_count") == len(sample)
             and len(genome.get("palette", [])) >= 4 and "warmth" in genome
             and "brightness_histogram8_mean" in genome and "line_thickness_est" in genome)
    check("V1", "게놈 생성 정상", v1_ok,
          f"exit={build['_exit']} sample_count={genome.get('sample_count')} palette={len(genome.get('palette', []))}종")

    member = sample[1]  # bibi
    variants = make_variants(member)

    # V2 동일 스타일 드리프트 낮음
    d_member = run_cli("drift", str(genome_path), str(member), "--json")
    check("V2", "동일 스타일 드리프트 낮음",
          d_member["_exit"] == 0 and d_member.get("score", 0) >= 70 and d_member.get("verdict") == "PASS",
          f"score={d_member.get('score')} verdict={d_member.get('verdict')}")

    # V3 색온도 변경 탐지
    d_warm = run_cli("drift", str(genome_path), str(variants["warm"]), "--json")
    wcomp = d_warm.get("components", {}).get("warmth", {})
    check("V3", "색온도 변경 탐지",
          wcomp.get("penalty", 0) >= 8 and d_warm.get("score", 100) <= d_member.get("score", 0) - 12,
          f"warmth_penalty={wcomp.get('penalty')} score={d_warm.get('score')} (원본 {d_member.get('score')})")

    # V4 팔레트 이탈 탐지
    d_hue = run_cli("drift", str(genome_path), str(variants["hue"]), "--json")
    pcomp = d_hue.get("components", {}).get("palette", {})
    check("V4", "팔레트 이탈 탐지",
          pcomp.get("penalty", 0) >= 8 and d_hue.get("score", 100) <= d_member.get("score", 0) - 10,
          f"palette_penalty={pcomp.get('penalty')} dist={pcomp.get('value')} score={d_hue.get('score')}")

    # V5 명암 이탈 탐지
    d_dark = run_cli("drift", str(genome_path), str(variants["dark"]), "--json")
    bcomp = d_dark.get("components", {}).get("brightness", {})
    hcomp = d_dark.get("components", {}).get("histogram", {})
    check("V5", "명암 이탈 탐지",
          (bcomp.get("penalty", 0) >= 8 or hcomp.get("penalty", 0) >= 8)
          and d_dark.get("score", 100) <= d_member.get("score", 0) - 12,
          f"brightness_penalty={bcomp.get('penalty')} histogram_penalty={hcomp.get('penalty')} score={d_dark.get('score')}")

    # V6 이식 후 드리프트 감소
    transplanted = ART / "v6_warm_transplanted.webp"
    tr = run_cli("transplant", str(genome_path), str(variants["warm"]), "-o", str(transplanted), "--json")
    check("V6", "이식 후 드리프트 감소",
          tr["_exit"] == 0 and transplanted.exists() and tr.get("improvement", 0) >= 10,
          f"before={tr.get('drift_before', {}).get('score')} after={tr.get('drift_after', {}).get('score')} improvement={tr.get('improvement')}")

    # V7 표정 빈칸 목록 정확성
    expr = run_cli("expressions", "bibi")
    expr_bad = run_cli("expressions", "no-such-character-xyz")
    missing = expr.get("missing", [])
    prompts_ok = all(m.get("prompt_en") and "bibi-model-sheet" in m["prompt_en"] for m in missing)
    check("V7", "표정 빈칸 목록 정확성",
          expr.get("matrix_total") == 12 and len(expr.get("have", [])) == 4
          and len(missing) == 8 and prompts_ok and expr_bad["_exit"] == 2,
          f"have={len(expr.get('have', []))} missing={len(missing)} prompts_ok={prompts_ok} unknown_exit={expr_bad['_exit']}")

    # V8 깨진 파일 처리
    d_broken = run_cli("drift", str(genome_path), str(variants["broken"]), "--json")
    mixed_genome = ART / "mixed_genome.json"
    b_mixed = run_cli("build", str(member), str(variants["broken"]), "-o", str(mixed_genome), "--json")
    check("V8", "깨진 파일 처리",
          d_broken["_exit"] == 3 and d_broken.get("verdict") == "ERROR"
          and "Traceback" not in d_broken.get("_stderr_tail", "")
          and b_mixed["_exit"] == 0 and b_mixed.get("skipped") == 1,
          f"drift_exit={d_broken['_exit']} verdict={d_broken.get('verdict')} mixed_skipped={b_mixed.get('skipped')}")

    # V9 빈 입력 처리
    b_empty = run_cli("build", "-o", str(ART / "empty_genome.json"), "--json")
    b_all_broken = run_cli("build", str(variants["broken"]), "-o", str(ART / "broken_genome.json"), "--json")
    check("V9", "빈 입력 처리",
          b_empty["_exit"] == 2 and b_empty.get("error") == "empty_input"
          and b_all_broken["_exit"] == 2 and b_all_broken.get("error") == "no_valid_images",
          f"empty_exit={b_empty['_exit']} err={b_empty.get('error')} / all_broken_exit={b_all_broken['_exit']} err={b_all_broken.get('error')}")

    # V10 게놈 버전 필드 검증
    created_ok = False
    try:
        datetime.fromisoformat(genome["created_at"])
        created_ok = True
    except Exception:
        pass
    check("V10", "게놈 버전 필드 검증",
          genome.get("schema") == "style-genome" and bool(genome.get("genome_version"))
          and created_ok and genome.get("sample_count") == len(genome.get("source_files", [])),
          f"schema={genome.get('schema')} version={genome.get('genome_version')} created_ok={created_ok} sample_count={genome.get('sample_count')}")

    passed = sum(1 for r in results.values() if r["pass"])
    report = {"round": args.round, "passed": passed, "total": len(results),
              "all_pass": passed == len(results), "variables": results,
              "scores": {"member": d_member.get("score"), "warm": d_warm.get("score"),
                         "hue": d_hue.get("score"), "dark": d_dark.get("score"),
                         "transplant_improvement": tr.get("improvement")}}
    (ART / f"composite_round{args.round}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n복합 검사 {args.round}차: {passed}/{len(results)} 통과" + (" — 전 변수 통과" if report["all_pass"] else " — 실패 변수 강화 후 전체 재검사 필요"))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
