#!/usr/bin/env python3
"""cutout_gate.py — 루루 크루 캐릭터 컷아웃 검수 게이트 (디자인·영상부)

모델 시트에서 extract_lib.extract_front()로 정면 컷아웃을 추출하고,
합성 전에 걸러야 할 결함을 자동 탐지한다.

탐지 항목
  - 몸통 잘림: 좌/우/상단 가장자리에 길게 이어지는 불투명 접촉(직선 절단 흔적)
  - 정면·측면 중복: 머리 후보 클러스터 2개 이상 + 몸통 컬럼 2개 이상이 겹칠 때 FAIL,
    머리 후보만 2개면 소품·날개 가능성을 WARN으로 표시해 육안 확인 유도
  - 비정상 종횡비: 전신 정면 뷰 기준 w/h 범위 이탈
  - 흰 잔재: 투명 경계 프린지의 근백색 비율, 분리된 근백색 덩어리
  - 분리된 하단 컴포넌트: 그림자 등으로 의심되는 하단 분리 덩어리

출력: HTML 리포트(썸네일 포함) + JSON 요약 + 콘솔 요약
종료 코드: 0 = FAIL 없음, 1 = FAIL 존재, 2 = 실행 오류

사용법:
  python3 cutout_gate.py
  python3 cutout_gate.py --stems bibi,luca --out-dir ./reports
  python3 cutout_gate.py --save-cutouts ./cutouts
"""
import argparse
import base64
import io
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

DEFAULT_PARTY_DIR = Path.home() / "workspace" / "party"

# --- 판정 임계값 (2026-12-16, 62명 전원 실측으로 보정) ---
EDGE_RUN_FAIL = 0.25      # 좌/우 가장자리 연속 접촉 비율(높이 대비)
EDGE_RUN_WARN = 0.12
EDGE_COV_WARN = 0.35      # 좌/우 가장자리 접촉 밀도
TOP_RUN_FAIL = 0.20       # 상단 가장자리 연속 접촉 비율(너비 대비)
TOP_RUN_WARN = 0.10
BOTTOM_COV_WARN = 0.85    # 하단 접촉 밀도 과다(지면·자락 병합 의심)
ASPECT_FAIL_HI = 0.85     # w/h
ASPECT_WARN_HI = 0.70
ASPECT_FAIL_LO = 0.22
ASPECT_WARN_LO = 0.28
FRINGE_FAIL = 0.25        # 경계 프린지 중 근백색 비율
FRINGE_WARN = 0.12
HEAD_MIN_W = 0.15         # 머리 후보 최소 너비(전체 너비 대비)
HEAD_MIN_H = 0.05         # 머리 후보 최소 높이(전체 높이 대비)
HEAD_TOP_Y = 0.06         # 머리 후보 상단이 이 안에 있어야 함
HEAD_BAND = 0.14          # 머리 후보를 찾는 상단 밴드 비율
COL_MIN_W = 0.15          # 몸통 컬럼 최소 너비
COL_OCCUPANCY = 0.45      # 몸통 컬럼으로 인정할 열 점유율
COL_VALLEY_MAX = 0.15     # 두 몸통 사이 골의 최대 열 점유율(진짜 중복은 골이 깊음)


def max_run(line):
    best = cur = 0
    for v in line:
        cur = cur + 1 if v else 0
        if cur > best:
            best = cur
    return best


def column_groups(mask, min_gap):
    groups, start, last, gap = [], None, None, 0
    for i, v in enumerate(mask):
        if v:
            if start is None:
                start = i
            last, gap = i, 0
        elif start is not None:
            gap += 1
            if gap > min_gap:
                groups.append((start, last))
                start, gap = None, 0
    if start is not None:
        groups.append((start, last))
    return groups


def check_cutout(im):
    """RGBA 컷아웃 1장을 검사해 (findings, metrics) 반환."""
    findings = []

    def add(code, severity, detail):
        findings.append({"code": code, "severity": severity, "detail": detail})

    arr = np.asarray(im)
    alpha = arr[:, :, 3]
    rgb = arr[:, :, :3].astype(np.int16)
    h, w = alpha.shape
    m = alpha > 128
    opaque = int(m.sum())
    metrics = {"width": w, "height": h, "aspect_wh": round(w / h, 3),
               "opaque_ratio": round(opaque / (w * h), 3)}

    if opaque < 0.02 * w * h:
        add("EMPTY", "FAIL", f"불투명 픽셀 비율 {metrics['opaque_ratio']:.3f} — 추출 실패 의심")
        return findings, metrics
    if opaque > 0.92 * w * h:
        add("ALPHA_BROKEN", "FAIL",
            f"불투명 픽셀 비율 {metrics['opaque_ratio']:.3f} — 배경 미제거/투명도 깨짐 의심")
    if h < 250:
        add("LOW_RES", "FAIL", f"컷아웃 높이 {h}px — 해상도 부족")
    elif h < 500:
        add("LOW_RES", "WARN", f"컷아웃 높이 {h}px — 해상도 낮음")

    # 1) 가장자리 접촉 (몸통 잘림)
    edges = {
        "left": (max_run(m[:, 0]) / h, float(m[:, 0].mean())),
        "right": (max_run(m[:, -1]) / h, float(m[:, -1].mean())),
        "top": (max_run(m[0, :]) / w, float(m[0, :].mean())),
        "bottom": (max_run(m[-1, :]) / w, float(m[-1, :].mean())),
    }
    metrics["edge"] = {k: {"run": round(r, 3), "cov": round(c, 3)} for k, (r, c) in edges.items()}
    for side in ("left", "right"):
        run, cov = edges[side]
        if run >= EDGE_RUN_FAIL:
            add(f"EDGE_CLIP_{side.upper()}", "FAIL",
                f"{side} 가장자리 연속 접촉 {run:.2f} — 몸통이 잘렸을 가능성")
        elif run >= EDGE_RUN_WARN or cov >= EDGE_COV_WARN:
            add(f"EDGE_TOUCH_{side.upper()}", "WARN",
                f"{side} 가장자리 접촉 run={run:.2f} cov={cov:.2f} — 날개·소품인지 육안 확인")
    run, cov = edges["top"]
    if run >= TOP_RUN_FAIL:
        add("EDGE_CLIP_TOP", "FAIL", f"상단 연속 접촉 {run:.2f} — 머리 상단 잘림 의심")
    elif run >= TOP_RUN_WARN:
        add("EDGE_TOUCH_TOP", "WARN", f"상단 접촉 run={run:.2f}")
    if edges["bottom"][1] >= BOTTOM_COV_WARN:
        add("EDGE_BOTTOM_DENSE", "WARN",
            f"하단 접촉 밀도 {edges['bottom'][1]:.2f} — 치맛자락·지면 병합 여부 확인")

    # 2) 정면·측면 중복 (머리 후보 + 몸통 컬럼 + 컬럼 사이 골)
    band = m[: max(1, int(h * HEAD_BAND)), :]
    lab, n = ndimage.label(band)
    heads = []
    if n:
        for i, sl in enumerate(ndimage.find_objects(lab), start=1):
            if sl is None:
                continue
            bw = sl[1].stop - sl[1].start
            bh = sl[0].stop - sl[0].start
            area = int((lab[sl] == i).sum())
            if (bw >= HEAD_MIN_W * w and bh >= HEAD_MIN_H * h
                    and sl[0].start <= HEAD_TOP_Y * h and area >= 0.005 * opaque):
                heads.append({"x0": sl[1].start, "x1": sl[1].stop,
                              "cx": round((sl[1].start + sl[1].stop) / 2 / w, 2),
                              "w": round(bw / w, 2)})
    colfrac = m.sum(axis=0) / h
    cols = [(a, b) for a, b in column_groups(colfrac > COL_OCCUPANCY, int(0.03 * w))
            if (b - a) >= COL_MIN_W * w]
    metrics["head_candidates"] = heads
    metrics["body_columns"] = len(cols)
    if len(heads) >= 2 and len(cols) >= 2:
        aligned = sum(1 for hd in heads
                      if any(hd["x0"] < b and hd["x1"] > a for a, b in cols))
        valley = float(colfrac[cols[0][1]:cols[1][0] + 1].min()) if cols[1][0] > cols[0][1] else 1.0
        metrics["column_valley"] = round(valley, 3)
        if aligned >= 2 and valley < COL_VALLEY_MAX:
            add("DUP_VIEW", "FAIL",
                f"머리 후보 {len(heads)}개 + 몸통 컬럼 {len(cols)}개(골 {valley:.2f}) — 정면·측면 중복 의심")
        else:
            add("HEAD_CANDIDATES", "WARN",
                f"머리 후보 {len(heads)}개(컬럼 정렬 {aligned}, 골 {valley:.2f}) — 육안 확인 필요")
    elif len(heads) >= 2:
        add("HEAD_CANDIDATES", "WARN",
            f"머리 후보 {len(heads)}개, 몸통 컬럼 {len(cols)}개 — 소품·날개 가능성, 육안 확인")

    # 3) 종횡비
    wh = w / h
    if wh > ASPECT_FAIL_HI or wh < ASPECT_FAIL_LO:
        add("ASPECT", "FAIL", f"w/h={wh:.3f} — 전신 정면 뷰 범위 이탈")
    elif wh > ASPECT_WARN_HI or wh < ASPECT_WARN_LO:
        add("ASPECT", "WARN", f"w/h={wh:.3f} — 넓은 소품·복장인지 확인")

    # 4) 흰 잔재
    near_white = (rgb.min(axis=2) > 240) & m
    eroded = ndimage.binary_erosion(m, iterations=2)
    fringe_zone = m & ~eroded
    fringe_white = float((near_white & fringe_zone).sum()) / max(1, int(fringe_zone.sum()))
    metrics["fringe_white"] = round(fringe_white, 3)
    metrics["white_ratio"] = round(float(near_white.sum()) / opaque, 3)
    if fringe_white > FRINGE_FAIL:
        add("WHITE_FRINGE", "FAIL", f"경계 프린지 근백색 비율 {fringe_white:.2f} — 흰 잔재 과다")
    elif fringe_white > FRINGE_WARN:
        add("WHITE_FRINGE", "WARN", f"경계 프린지 근백색 비율 {fringe_white:.2f}")

    # 5) 분리 컴포넌트 (흰 덩어리 / 하단 그림자)
    lab2, n2 = ndimage.label(m)
    if n2 > 1:
        sizes = ndimage.sum(m, lab2, range(1, n2 + 1))
        main_id = int(np.argmax(sizes)) + 1
        for i, sl in enumerate(ndimage.find_objects(lab2), start=1):
            if i == main_id or sl is None:
                continue
            frac = float(sizes[i - 1]) / float(sizes[main_id - 1])
            if frac < 0.01:
                continue
            comp = lab2[sl] == i
            mean_min = float(rgb[sl][comp].min(axis=1).mean()) if comp.any() else 0
            if mean_min > 235:
                sev = "FAIL" if frac >= 0.05 else "WARN"
                add("WHITE_BLOB", sev,
                    f"분리된 근백색 덩어리(본체 대비 {frac:.1%}, y={sl[0].start / h:.2f}~{sl[0].stop / h:.2f})")
            elif sl[0].start >= 0.75 * h and frac >= 0.03:
                add("DETACHED_LOWER", "WARN",
                    f"하단 분리 컴포넌트(본체 대비 {frac:.1%}, y={sl[0].start / h:.2f}~) — 그림자 잔재 의심")
    return findings, metrics


def verdict(findings):
    if any(f["severity"] == "FAIL" for f in findings):
        return "FAIL"
    if findings:
        return "WARN"
    return "PASS"


def thumb_data_uri(im, max_h=260):
    t = im.copy()
    t.thumbnail((max_h, max_h))
    buf = io.BytesIO()
    t.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def render_html(results, generated_at):
    counts = {v: sum(1 for r in results if r["verdict"] == v) for v in ("PASS", "WARN", "FAIL")}
    order = {"FAIL": 0, "WARN": 1, "PASS": 2}
    cards = []
    for r in sorted(results, key=lambda x: (order[x["verdict"]], x["stem"])):
        v = r["verdict"]
        items = "".join(
            f'<li><span class="sev {f["severity"]}">{f["severity"]}</span> '
            f'<code>{f["code"]}</code> {f["detail"]}</li>' for f in r["findings"]
        ) or "<li>이상 없음</li>"
        m = r.get("metrics", {})
        meta = (f'{m.get("width", "-")}x{m.get("height", "-")} · w/h {m.get("aspect_wh", "-")} · '
                f'머리후보 {len(m.get("head_candidates", []))} · 컬럼 {m.get("body_columns", "-")} · '
                f'프린지백 {m.get("fringe_white", "-")}')
        img = f'<img src="{r["thumb"]}" alt="{r["stem"]}">' if r.get("thumb") else '<div class="noimg">추출 실패</div>'
        cards.append(f"""
<article class="card {v}" data-verdict="{v}">
  <header><strong>{r["stem"]}</strong><span class="badge {v}">{v}</span></header>
  <div class="thumb">{img}</div>
  <p class="meta">{meta}</p>
  <ul>{items}</ul>
</article>""")
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<title>컷아웃 검수 게이트 리포트</title>
<style>
body{{font-family:system-ui,sans-serif;margin:24px;background:#f6f7f9;color:#1c2333}}
h1{{font-size:20px}} .summary{{margin:8px 0 16px}}
.badge,.sev{{border-radius:4px;padding:1px 7px;font-size:12px;font-weight:700;color:#fff}}
.PASS{{background:#2e9e5b}} .WARN{{background:#e09f1f}} .FAIL{{background:#d64545}}
.filters button{{margin-right:6px;padding:5px 12px;border:1px solid #c8cedb;border-radius:6px;background:#fff;cursor:pointer}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:14px;margin-top:14px}}
.card{{background:#fff;border:1px solid #dde2ec;border-radius:10px;padding:10px}}
.card.FAIL{{border-color:#d64545;border-width:2px}} .card.WARN{{border-color:#e09f1f}}
.card header{{display:flex;justify-content:space-between;align-items:center}}
.thumb{{height:270px;display:flex;align-items:center;justify-content:center;margin:8px 0;
background:repeating-conic-gradient(#e8ebf1 0% 25%,#fff 0% 50%) 0 0/18px 18px;border-radius:6px}}
.thumb img{{max-height:260px;max-width:100%}}
.meta{{font-size:12px;color:#5a6478}} ul{{font-size:12px;padding-left:16px;margin:6px 0}}
code{{background:#eef1f6;padding:0 4px;border-radius:3px}}
</style></head><body>
<h1>컷아웃 검수 게이트 리포트</h1>
<p class="summary">생성 {generated_at} · 전체 {len(results)}명 ·
<span class="badge PASS">PASS {counts["PASS"]}</span>
<span class="badge WARN">WARN {counts["WARN"]}</span>
<span class="badge FAIL">FAIL {counts["FAIL"]}</span></p>
<div class="filters">
<button onclick="f('ALL')">전체</button><button onclick="f('FAIL')">FAIL</button>
<button onclick="f('WARN')">WARN</button><button onclick="f('PASS')">PASS</button>
</div>
<div class="grid">{''.join(cards)}</div>
<script>
function f(v){{document.querySelectorAll('.card').forEach(c=>{{
c.style.display=(v==='ALL'||c.dataset.verdict===v)?'':'none';}});}}
</script>
</body></html>"""


def main():
    ap = argparse.ArgumentParser(description="캐릭터 컷아웃 검수 게이트")
    ap.add_argument("--party-dir", type=Path, default=DEFAULT_PARTY_DIR,
                    help="extract_lib.py가 있는 파티 디렉터리")
    ap.add_argument("--images-dir", type=Path, default=None,
                    help="모델 시트 이미지 디렉터리 (기본: <party-dir>/characters/images)")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "reports",
                    help="리포트 출력 디렉터리")
    ap.add_argument("--stems", default=None, help="검사할 stem 쉼표 목록 (기본: 전원)")
    ap.add_argument("--save-cutouts", type=Path, default=None,
                    help="추출한 컷아웃 PNG를 저장할 디렉터리")
    args = ap.parse_args()

    images_dir = args.images_dir or (args.party_dir / "characters" / "images")
    if not images_dir.is_dir():
        print(f"ERROR: 이미지 디렉터리 없음: {images_dir}", file=sys.stderr)
        return 2
    sys.path.insert(0, str(args.party_dir))
    try:
        import extract_lib
    except ImportError as e:
        print(f"ERROR: extract_lib import 실패: {e}", file=sys.stderr)
        return 2
    extract_lib.IMG = str(images_dir)

    if args.stems:
        stems = [s.strip() for s in args.stems.split(",") if s.strip()]
    else:
        stems = sorted(p.name[: -len("-model-sheet.webp")]
                       for p in images_dir.glob("*-model-sheet.webp"))
    if not stems:
        print("ERROR: 검사 대상 없음", file=sys.stderr)
        return 2

    if args.save_cutouts:
        args.save_cutouts.mkdir(parents=True, exist_ok=True)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    results = []
    for stem in stems:
        entry = {"stem": stem}
        try:
            im = extract_lib.extract_front(stem)
        except Exception as e:  # 추출 실패는 FAIL로 기록하고 계속 진행
            entry.update(verdict="FAIL", metrics={},
                         findings=[{"code": "EXTRACT_FAIL", "severity": "FAIL",
                                    "detail": f"extract_front 실패: {e}"}])
            results.append(entry)
            print(f"FAIL {stem}: EXTRACT_FAIL {e}")
            continue
        findings, metrics = check_cutout(im)
        entry.update(verdict=verdict(findings), findings=findings, metrics=metrics,
                     thumb=thumb_data_uri(im))
        if args.save_cutouts:
            im.save(args.save_cutouts / f"{stem}-cutout.png")
        results.append(entry)
        codes = ",".join(f'{f["code"]}({f["severity"]})' for f in findings) or "-"
        print(f'{entry["verdict"]:4s} {stem:12s} {metrics["width"]}x{metrics["height"]} '
              f'w/h={metrics["aspect_wh"]:.3f} {codes}')

    warnings = [f"구버전 파일 존재(검사 제외): {p.name}"
                for p in sorted(images_dir.glob("*-model-sheet-v1.webp"))]
    for wmsg in warnings:
        print(f"WARNING: {wmsg}")

    generated_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    counts = {v: sum(1 for r in results if r["verdict"] == v) for v in ("PASS", "WARN", "FAIL")}
    html_path = args.out_dir / "cutout-gate-report.html"
    json_path = args.out_dir / "cutout-gate-report.json"
    html_path.write_text(render_html(results, generated_at), encoding="utf-8")
    json_path.write_text(json.dumps(
        {"generated_at": generated_at, "counts": counts, "warnings": warnings,
         "results": [{k: v for k, v in r.items() if k != "thumb"} for r in results]},
        ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n전체 {len(results)}명 — PASS {counts['PASS']} / WARN {counts['WARN']} / FAIL {counts['FAIL']}")
    print(f"리포트: {html_path}\nJSON:   {json_path}")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
