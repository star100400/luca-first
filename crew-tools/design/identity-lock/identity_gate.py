#!/usr/bin/env python3
"""identity_gate.py — 캐릭터 동일성 잠금 게이트 (디자인·영상부)

새 이미지가 주장하는 캐릭터(stem)와 같은 인물인지 registry.json 지문과
대조해 0~100점으로 채점한다.

채점 (가중치)
  머리 색상 25 · 눈 색상 5 · 의상 색상 분포 35 · 실루엣 10 ·
  영역별 색상 프로파일 10 · 종족 특징 15
  (포즈 변화에 강한 색상 항목 중심. 실루엣·영역 프로파일은 포즈 민감도가 높아 낮은 가중)
보정 규칙
  - 다른 캐릭터와 더 잘 맞으면(최고 타인 점수 > 주장 점수+8) 69점 이하로 제한
  - 해상도 부족(전경 높이 <128px)은 반려, <256px는 84점 이하로 제한
  - 내부 구멍(가림 의심) 비율이 높으면 감점 + 경고
판정: 85 이상 통과(exit 0) · 70~84 경고+수정 제안(exit 2) · 70 미만 반려(exit 1)

사용법:
  python3 identity_gate.py <이미지> <stem>
  python3 identity_gate.py <이미지> <stem> --json
  python3 identity_gate.py --heatmap heatmap.html   # 62명 전체 대조 히트맵
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fingerprint import extract_features, lab_dist, load_registry, to_cutout  # noqa: E402

WEIGHTS = {"hair": 25, "eye": 5, "outfit": 30, "silhouette": 15,
           "band": 10, "species": 15}


def _dist_score(d, full=6.0, zero=45.0):
    if d <= full:
        return 100.0
    if d >= zero:
        return 0.0
    return 100.0 * (1 - (d - full) / (zero - full))


def _hist_intersection(a, b):
    return float(np.minimum(np.asarray(a), np.asarray(b)).sum())


def _cluster_match_score(reg_clusters, cand_clusters):
    """레지스트리 클러스터마다 후보에서 가장 가까운 중심까지의 거리로 채점."""
    if not reg_clusters or not cand_clusters:
        return 0.0
    total = 0.0
    wsum = 0.0
    for rc in reg_clusters:
        d = min(lab_dist(rc["lab"], cc["lab"]) for cc in cand_clusters)
        total += rc["weight"] * _dist_score(d, full=8.0, zero=50.0)
        wsum += rc["weight"]
    return total / wsum if wsum else 0.0


def score_features(cand, reg):
    """후보 특징 vs 레지스트리 특징 -> (총점, 항목별 점수 dict)"""
    parts = {}

    # 머리 색상: 대표 클러스터 거리 + 클러스터 집합 매칭
    d_hair = lab_dist(cand["hair_lab"], reg["hair_lab"])
    s_hair_main = _dist_score(d_hair, full=7.0, zero=48.0)
    s_hair_set = _cluster_match_score(reg["hair_clusters"], cand["hair_clusters"])
    parts["hair"] = 0.65 * s_hair_main + 0.35 * s_hair_set

    # 눈 색상: 양쪽 신뢰도가 있을 때만 거리 채점, 아니면 중립 55
    if cand.get("eye_lab") and reg.get("eye_lab") and \
            cand.get("eye_conf", 0) >= 0.15 and reg.get("eye_conf", 0) >= 0.15:
        parts["eye"] = _dist_score(lab_dist(cand["eye_lab"], reg["eye_lab"]),
                                    full=16.0, zero=75.0)
    else:
        parts["eye"] = 55.0

    # 의상 색상 분포: 히스토그램 교집합 + 클러스터 매칭
    outfit_hist_c = (np.asarray(cand["hist_torso"]) * 0.6 +
                     np.asarray(cand["hist_legs"]) * 0.4)
    outfit_hist_r = (np.asarray(reg["hist_torso"]) * 0.6 +
                     np.asarray(reg["hist_legs"]) * 0.4)
    s_hist = _hist_intersection(outfit_hist_c, outfit_hist_r) * 100
    s_clust = _cluster_match_score(reg["outfit_clusters"], cand["outfit_clusters"])
    parts["outfit"] = 0.55 * s_hist + 0.45 * s_clust

    # 실루엣: 종횡비 + 행 프로파일
    rel = abs(cand["aspect"] - reg["aspect"]) / max(reg["aspect"], 1e-6)
    s_aspect = float(np.clip(100 * (1 - max(rel - 0.12, 0) / 0.85), 0, 100))
    prof_diff = float(np.mean(np.abs(np.asarray(cand["row_profile"]) -
                                     np.asarray(reg["row_profile"]))))
    s_prof = float(np.clip(100 * (1 - max(prof_diff - 0.04, 0) / 0.42), 0, 100))
    if cand.get("col_profile") and reg.get("col_profile"):
        col_diff = float(np.mean(np.abs(np.asarray(cand["col_profile"]) -
                                        np.asarray(reg["col_profile"]))))
        s_col = float(np.clip(100 * (1 - max(col_diff - 0.04, 0) / 0.42), 0, 100))
        parts["silhouette"] = 0.30 * s_aspect + 0.45 * s_prof + 0.25 * s_col
    else:
        parts["silhouette"] = 0.45 * s_aspect + 0.55 * s_prof

    # 영역별 색상 프로파일 + 공간 격자 색상
    band_scores = [
        _hist_intersection(cand["hist_head"], reg["hist_head"]),
        _hist_intersection(cand["hist_torso"], reg["hist_torso"]),
        _hist_intersection(cand["hist_legs"], reg["hist_legs"]),
    ]
    band_mean = float(np.mean(band_scores)) * 100
    if cand.get("grid_hist") and reg.get("grid_hist"):
        cell_scores = []
        for cg, rg in zip(cand["grid_hist"], reg["grid_hist"]):
            if sum(cg) == 0 and sum(rg) == 0:
                continue
            cell_scores.append(_hist_intersection(cg, rg))
        grid_score = float(np.mean(cell_scores)) * 100 if cell_scores else band_mean
        parts["band"] = 0.45 * band_mean + 0.55 * grid_score
    else:
        parts["band"] = band_mean

    # 종족 특징: 귀·꼬리 신호 대조. 기대치가 높은데 후보에 없으면 강하게 감점.
    def sig_score(c, r):
        d = abs(c - r)
        s = 100 - d * 170
        if r >= 0.35 and c < 0.12:
            s = min(s, 15.0)
        if r < 0.12 and c >= 0.45:
            s = min(s, 30.0)
        return float(np.clip(s, 0, 100))

    parts["species"] = 0.55 * sig_score(cand["ear_signal"], reg["ear_signal"]) + \
        0.45 * sig_score(cand["tail_signal"], reg["tail_signal"])

    total = sum(parts[k] * WEIGHTS[k] for k in WEIGHTS) / 100.0
    return total, parts


def evaluate(image_path, stem, registry):
    """이미지 1장 평가. (판정 dict) 반환. 오류 시 verdict='error'."""
    chars = registry["characters"]
    if stem not in chars:
        return {"verdict": "reject", "score": 0.0, "stem": stem,
                "reason": f"레지스트리에 없는 캐릭터: {stem}",
                "suggestions": ["stem 철자를 확인하거나 fingerprint.py --build로 레지스트리를 갱신하라"],
                "parts": {}, "flags": ["unknown_stem"]}
    try:
        im = Image.open(image_path)
        im.load()
    except Exception as e:
        return {"verdict": "reject", "score": 0.0, "stem": stem,
                "reason": f"이미지를 열 수 없음: {e}",
                "suggestions": ["파일이 손상됐거나 지원하지 않는 형식이다. 원본을 다시 내보내라"],
                "parts": {}, "flags": ["broken_file"]}
    try:
        cutout = to_cutout(im)
        cand = extract_features(cutout)
    except Exception as e:
        return {"verdict": "reject", "score": 0.0, "stem": stem,
                "reason": f"특징 추출 실패: {e}",
                "suggestions": ["캐릭터 전경이 식별되는 이미지인지 확인하라"],
                "parts": {}, "flags": ["extract_failed"]}

    reg = chars[stem]["features"]
    score, parts = score_features(cand, reg)
    flags = []
    suggestions = []
    caps = []

    # 타인 최고 점수 대조 (정체성 혼동 탐지)
    others = []
    for other_stem, entry in chars.items():
        if other_stem == stem:
            continue
        s, _ = score_features(cand, entry["features"])
        others.append((s, other_stem))
    others.sort(reverse=True)
    best_other_score, best_other = others[0]
    if best_other_score > score + 10 and best_other_score >= 78:
        caps.append(69.0)
        flags.append("identity_confusion")
        suggestions.append(
            f"이 이미지는 {stem}보다 {best_other}({chars[best_other]['name_ko']})와 "
            f"더 일치한다 (타인 최고 {best_other_score:.1f}점). 캐릭터를 잘못 지정했거나 "
            f"타 캐릭터 이미지가 섞였다")
    elif best_other_score > score + 3:
        caps.append(84.0)
        flags.append("close_other_match")
        suggestions.append(
            f"{best_other}({chars[best_other]['name_ko']})와도 가깝다 "
            f"({best_other_score:.1f}점). 머리·의상 디테일을 육안으로 대조하라")

    # 정체성 치명 모순 캡 — 단일 항목의 완전한 붕괴는 총점으로 희석되지 않는다
    ear_collapse = reg["ear_signal"] >= 0.35 and cand["ear_signal"] < 0.12
    tail_collapse = reg["tail_signal"] >= 0.35 and cand["tail_signal"] < 0.12
    if ear_collapse or tail_collapse:
        caps.append(84.0)
        flags.append("species_feature_missing")
        missing = []
        if ear_collapse:
            missing.append(f"귀 신호 {cand['ear_signal']:.2f} (기준 {reg['ear_signal']:.2f})")
        if tail_collapse:
            missing.append(f"꼬리 신호 {cand['tail_signal']:.2f} (기준 {reg['tail_signal']:.2f})")
        suggestions.append("종족 특징이 사라졌다: " + ", ".join(missing) +
                           ". 귀·꼬리를 복원하지 않으면 통과할 수 없다")
        if (ear_collapse and tail_collapse) or parts["species"] <= 30:
            caps.append(69.0)
    if parts["hair"] < 20:
        caps.append(69.0)
        flags.append("hair_color_mismatch")
    if parts["outfit"] < 35:
        caps.append(69.0)
        flags.append("outfit_color_mismatch")

    # 해상도
    if cand["fg_height"] < 128:
        caps.append(69.0)
        flags.append("low_resolution")
        suggestions.append(f"전경 높이가 {cand['fg_height']}px로 부족하다. "
                           f"256px 이상 원본으로 다시 검수하라")
    elif cand["fg_height"] < 256:
        caps.append(84.0)
        flags.append("low_resolution")
        suggestions.append(f"전경 높이 {cand['fg_height']}px — 고해상도 원본 대조를 권장한다")

    # 가림 의심 (내부 구멍)
    if cand["hole_ratio"] > 0.05:
        penalty = min(25.0, (cand["hole_ratio"] - 0.05) * 220)
        score -= penalty
        flags.append("occlusion_suspect")
        suggestions.append(f"내부 빈 영역 비율 {cand['hole_ratio']:.2f} — 부분 가림/지워진 "
                           f"영역이 의심된다. 가려진 부위를 복원해 다시 검수하라")

    # 항목별 수정 제안
    if parts["hair"] < 60:
        suggestions.append(
            f"머리 색상 불일치 (후보 Lab {cand['hair_lab']} vs 기준 {reg['hair_lab']}"
            + (f", 시트 서술: {chars[stem]['hair_keyword']}" if chars[stem].get("hair_keyword") else "")
            + "). 머리색을 기준 시트 색으로 되돌려라")
    if parts["outfit"] < 60:
        suggestions.append("의상 색상 분포가 기준과 크게 다르다. 의상 팔레트를 기준 시트와 대조하라")
    if parts["species"] < 55:
        kw = ", ".join(chars[stem].get("species_keywords") or []) or chars[stem]["species"]
        suggestions.append(
            f"종족 특징 신호 약함 (귀 후보 {cand['ear_signal']:.2f}/기준 {reg['ear_signal']:.2f}, "
            f"꼬리 후보 {cand['tail_signal']:.2f}/기준 {reg['tail_signal']:.2f}). "
            f"기준 특징: {kw}. 귀·꼬리 등 종족 특징을 복원하라")
    if parts["silhouette"] < 55:
        suggestions.append(
            f"실루엣 불일치 (종횡비 후보 {cand['aspect']:.2f}/기준 {reg['aspect']:.2f}). "
            f"체형·포즈·소품 배치를 확인하라")
    if parts["eye"] < 45 and cand.get("eye_lab") and reg.get("eye_lab"):
        suggestions.append(
            f"눈 색상 불일치 의심 (후보 Lab {cand['eye_lab']} vs 기준 {reg['eye_lab']}"
            + (f", 시트 서술: {chars[stem]['eye_keyword']}" if chars[stem].get("eye_keyword") else "")
            + ")")

    for cap in caps:
        score = min(score, cap)
    score = float(np.clip(score, 0, 100))

    if score >= 85:
        verdict = "pass"
    elif score >= 70:
        verdict = "warn"
    else:
        verdict = "reject"
    if verdict == "warn" and not suggestions:
        suggestions.append("경계 구간이다. 항목별 점수를 보고 낮은 항목부터 육안 대조하라")

    return {
        "verdict": verdict, "score": round(score, 2), "stem": stem,
        "name_ko": chars[stem]["name_ko"], "image": str(image_path),
        "parts": {k: round(v, 2) for k, v in parts.items()},
        "best_other": {"stem": best_other, "score": round(best_other_score, 2)},
        "flags": flags, "suggestions": suggestions,
        "candidate": {"fg_height": cand["fg_height"], "aspect": cand["aspect"],
                      "ear_signal": cand["ear_signal"], "tail_signal": cand["tail_signal"],
                      "hair_lab": cand["hair_lab"], "hole_ratio": cand["hole_ratio"]},
    }


def build_heatmap(registry, out_path):
    """62명 전체 대조(레지스트리 지문끼리) 히트맵 HTML 생성."""
    stems = list(registry["characters"].keys())
    matrix = {}
    for a in stems:
        row = {}
        fa = registry["characters"][a]["features"]
        for b in stems:
            fb = registry["characters"][b]["features"]
            s, _ = score_features(fa, fb)
            row[b] = round(s, 1)
        matrix[a] = row

    def color(s, diag):
        if diag:
            return "#2e7d32"
        if s >= 85:
            return "#c62828"
        if s >= 70:
            return "#ef6c00"
        if s >= 55:
            return "#f9a825"
        if s >= 40:
            return "#c0ca33"
        return "#e8f5e9"

    confusions = []
    for a in stems:
        for b in stems:
            if a != b and matrix[a][b] >= 70:
                confusions.append((matrix[a][b], a, b))
    confusions.sort(reverse=True)

    head = "".join(f"<th title='{s}'>{s[:4]}</th>" for s in stems)
    rows = []
    for a in stems:
        cells = []
        for b in stems:
            s = matrix[a][b]
            cells.append(f"<td style='background:{color(s, a == b)}' "
                         f"title='{a} vs {b}: {s}'>{int(s)}</td>")
        rows.append(f"<tr><th>{a}</th>{''.join(cells)}</tr>")
    conf_html = "".join(
        f"<li>{a} → {b}: {s}점</li>" for s, a, b in confusions[:30]) or "<li>없음</li>"
    html = f"""<!DOCTYPE html><html lang="ko"><head><meta charset="utf-8">
<title>루루 크루 정체성 대조 히트맵</title>
<style>body{{font-family:sans-serif}}table{{border-collapse:collapse;font-size:9px}}
td,th{{border:1px solid #ccc;padding:1px 2px;text-align:center}}
th{{background:#37474f;color:#fff}}</style></head><body>
<h2>루루 크루 62명 정체성 대조 히트맵</h2>
<p>행 = 후보 이미지 캐릭터, 열 = 대조 기준 캐릭터. 대각선(초록)은 본인 대조.
타인 대조에서 70 이상(주황·빨강)이면 혼동 위험 쌍이다.</p>
<h3>혼동 위험 쌍 (타인 점수 70 이상, 상위 30)</h3><ul>{conf_html}</ul>
<table><tr><th></th>{head}</tr>{''.join(rows)}</table>
</body></html>"""
    Path(out_path).write_text(html, encoding="utf-8")
    return {"path": str(out_path), "confusions": confusions[:30], "matrix": matrix}


def print_report(r):
    mark = {"pass": "통과", "warn": "경고", "reject": "반려"}.get(r["verdict"], r["verdict"])
    print(f"[{mark}] {r.get('stem')} ({r.get('name_ko', '?')}) — {r['score']:.1f}점")
    if r.get("reason"):
        print(f"  사유: {r['reason']}")
    if r.get("parts"):
        print("  항목: " + " · ".join(
            f"{k} {v:.0f}(가중 {WEIGHTS[k]})" for k, v in r["parts"].items()))
    if r.get("best_other"):
        print(f"  타인 최고: {r['best_other']['stem']} {r['best_other']['score']:.1f}점")
    if r.get("flags"):
        print(f"  플래그: {', '.join(r['flags'])}")
    for s in r.get("suggestions", []):
        print(f"  제안: {s}")


def main():
    ap = argparse.ArgumentParser(description="캐릭터 동일성 잠금 게이트")
    ap.add_argument("image", nargs="?", help="검사할 이미지 경로")
    ap.add_argument("stem", nargs="?", help="주장하는 캐릭터 stem")
    ap.add_argument("--registry", default=None)
    ap.add_argument("--json", action="store_true", help="JSON 출력")
    ap.add_argument("--heatmap", metavar="OUT", help="62명 전체 대조 히트맵 HTML 생성 후 종료")
    args = ap.parse_args()

    try:
        registry = load_registry(args.registry)
    except FileNotFoundError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    if args.heatmap:
        res = build_heatmap(registry, args.heatmap)
        print(f"히트맵 생성: {res['path']}")
        print(f"혼동 위험 쌍(타인 70 이상): {len(res['confusions'])}쌍")
        for s, a, b in res["confusions"][:10]:
            print(f"  {a} → {b}: {s}점")
        return 0

    if not args.image or not args.stem:
        ap.print_help()
        return 1

    r = evaluate(args.image, args.stem, registry)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        print_report(r)
    return {"pass": 0, "warn": 2, "reject": 1}.get(r["verdict"], 1)


if __name__ == "__main__":
    sys.exit(main())
