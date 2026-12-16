#!/usr/bin/env python3
"""composite_qa.py — 루루 크루 합성 이미지 검수 게이트.

합성 결과 이미지(단체샷 등)에 대해 다음을 검사한다.
  1. 파일 유효성: 존재, 크기, PIL 전체 디코딩/형식 검증 (확장자와 실제 형식 일치 포함)
  2. 해상도: 최소 가로/세로 기준
  3. 흰 배경 잔재: 이미지 가장자리 띠(edge band)의 근백색 픽셀 비율
     (모델 시트 흰 배경이 합성 결과에 남았는지 탐지)
  4. 투명 알파 잔재: 알파 채널이 있으면 가장자리 띠의 투명 픽셀 비율
     (배경 없이 컷아웃만 남은 합성본 탐지; 전부 불투명한 RGBA는 통과)
  5. 인원 수 대조: 기대 인원 수(--expected)와 컷아웃/모델 시트 파일 수 대조
  6. 컨택트 시트 생성: 합성 결과와 컷아웃 썸네일을 라벨과 함께 한 장으로
     (저장 실패 시 크래시 없이 실패로 기록하고 리포트를 남긴다)

통과/실패는 종료 코드(0=통과, 1=실패)와 리포트 파일(Markdown + JSON)로 알린다.

사용 예:
  python3 composite_qa.py group62.webp dept-code.webp --expected 62 \
      --cutouts-dir ~/workspace/party/characters/images \
      --cutout-pattern '*-model-sheet.webp' \
      --contact-sheet contact_sheet.webp --report composite_qa_report.md
"""
import argparse
import fnmatch
import json
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

WHITE_MIN = 240  # 근백색 판정: RGB 최소값이 이보다 크면 흰색으로 본다
ALPHA_TRANSPARENT_MAX = 128  # 투명 판정: 알파가 이보다 작으면 투명으로 본다
IMAGE_FORMATS = {".webp": "WEBP", ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG",
                 ".gif": "GIF", ".bmp": "BMP"}


def _edge_band(arr: np.ndarray, band: int) -> np.ndarray:
    h, w = arr.shape[:2]
    band = max(1, min(band, h // 2, w // 2))
    if arr.ndim == 3:
        return np.concatenate([
            arr[:band].reshape(-1, arr.shape[2]), arr[-band:].reshape(-1, arr.shape[2]),
            arr[:, :band].reshape(-1, arr.shape[2]), arr[:, -band:].reshape(-1, arr.shape[2])])
    return np.concatenate([
        arr[:band].reshape(-1), arr[-band:].reshape(-1),
        arr[:, :band].reshape(-1), arr[:, -band:].reshape(-1)])


def edge_white_ratio(arr: np.ndarray, band: int) -> float:
    return float((_edge_band(arr, band).min(axis=1) > WHITE_MIN).mean())


def edge_transparent_ratio(alpha: np.ndarray, band: int) -> float:
    return float((_edge_band(alpha, band) < ALPHA_TRANSPARENT_MAX).mean())


def check_composite(path: Path, min_w: int, min_h: int,
                    edge_fail: float, edge_warn: float) -> dict:
    r = {"composite": str(path), "exists": path.is_file(), "size": None,
         "format": None, "width": None, "height": None, "mode": None,
         "resolution_ok": False, "edge_white_ratio": None,
         "overall_white_ratio": None, "edge_band_px": None,
         "edge_transparent_ratio": None, "overall_transparent_ratio": None,
         "warnings": [], "ok": False, "error": None}
    if not r["exists"]:
        r["error"] = "파일이 없음"
        return r
    r["size"] = path.stat().st_size
    if r["size"] == 0:
        r["error"] = "파일 크기가 0"
        return r
    alpha = None
    try:
        with Image.open(path) as im:
            im.verify()
        with Image.open(path) as im:
            r["format"] = im.format
            r["width"], r["height"] = im.size
            r["mode"] = im.mode
            im.load()  # 전체 디코딩 강제 (verify를 통과하는 절단 파일도 잡는다)
            rgb = im.convert("RGB")
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                alpha = np.asarray(im.convert("RGBA").split()[3])
        arr = np.asarray(rgb)
    except Exception as e:  # noqa: BLE001
        r["error"] = f"이미지 디코딩 실패: {type(e).__name__}: {e}"
        return r
    r["resolution_ok"] = r["width"] >= min_w and r["height"] >= min_h
    band = max(4, min(r["width"], r["height"]) // 100)
    r["edge_band_px"] = band
    r["edge_white_ratio"] = round(edge_white_ratio(arr, band), 4)
    r["overall_white_ratio"] = round(float((arr.min(axis=2) > WHITE_MIN).mean()), 4)
    errors = []
    if not r["resolution_ok"]:
        errors.append(f"해상도 {r['width']}x{r['height']} < 최소 {min_w}x{min_h}")
    if r["edge_white_ratio"] > edge_fail:
        errors.append(f"가장자리 흰 픽셀 비율 {r['edge_white_ratio']:.1%} > "
                      f"실패 기준 {edge_fail:.0%} (흰 배경 잔재 의심)")
    elif r["edge_white_ratio"] > edge_warn:
        r["warnings"].append(f"가장자리 흰 픽셀 비율 {r['edge_white_ratio']:.1%} > "
                             f"경고 기준 {edge_warn:.0%}")
    ext = path.suffix.lower()
    if ext in IMAGE_FORMATS and r["format"] != IMAGE_FORMATS[ext]:
        errors.append(f"확장자 {ext} 기대 형식 {IMAGE_FORMATS[ext]}, 실제 {r['format']}")
    if alpha is not None:
        r["edge_transparent_ratio"] = round(edge_transparent_ratio(alpha, band), 4)
        r["overall_transparent_ratio"] = round(
            float((alpha < ALPHA_TRANSPARENT_MAX).mean()), 4)
        if r["edge_transparent_ratio"] > edge_fail or r["overall_transparent_ratio"] > 0.5:
            errors.append(
                f"투명 알파 잔재: 가장자리 투명 비율 {r['edge_transparent_ratio']:.1%}, "
                f"전체 투명 비율 {r['overall_transparent_ratio']:.1%} (배경 없는 합성본 의심)")
        elif r["edge_transparent_ratio"] > edge_warn:
            r["warnings"].append(
                f"가장자리 투명 비율 {r['edge_transparent_ratio']:.1%} > "
                f"경고 기준 {edge_warn:.0%}")
    r["error"] = "; ".join(errors) if errors else None
    r["ok"] = not errors
    return r


def count_cutouts(cutouts_dir: Path, pattern: str, expected: int | None) -> dict:
    r = {"dir": str(cutouts_dir), "pattern": pattern, "expected": expected,
         "files": [], "count": 0, "ok": None, "error": None}
    if not cutouts_dir.is_dir():
        r["error"] = "컷아웃 디렉터리가 없음"
        r["ok"] = False
        return r
    files = sorted(p for p in cutouts_dir.iterdir()
                   if p.is_file() and fnmatch.fnmatch(p.name, pattern))
    r["files"] = [p.name for p in files]
    r["count"] = len(files)
    if expected is not None:
        r["ok"] = r["count"] == expected
        if not r["ok"]:
            r["error"] = f"컷아웃 {r['count']}장 ≠ 기대 인원 {expected}명"
    return r


def make_contact_sheet(composites: list, cutout_files: list, out: Path,
                       cols: int, thumb_w: int, include_cutouts: bool) -> dict:
    items = []  # (label, path, is_composite)
    cols = max(1, cols)
    thumb_w = max(16, thumb_w)
    for c in composites:
        if Path(c["composite"]).is_file() and c["width"]:
            verdict = "PASS" if c["ok"] else "FAIL"
            items.append((f"{Path(c['composite']).name}\n{c['width']}x{c['height']} "
                          f"edge_white={c['edge_white_ratio']} [{verdict}]",
                          Path(c["composite"]), True))
    cut_items = []
    if include_cutouts:
        for f in cutout_files:
            stem = f.name
            for suf in ("-model-sheet.webp", "-model-sheet.png"):
                if stem.endswith(suf):
                    stem = stem[: -len(suf)]
            cut_items.append((stem, f, False))
    if not items and not cut_items:
        return {"path": str(out), "ok": False, "error": "시트에 넣을 이미지가 없음"}

    label_h = 30
    comp_h = int(thumb_w * 0.55)
    cut_h = thumb_w
    pad = 8

    def draw_block(draw_items, cell_w, cell_h, ncols, sheet, y0, title):
        draw = ImageDraw.Draw(sheet)
        draw.text((pad, y0), title, fill=(20, 20, 20))
        y0 += 22
        for i, (label, p, _c) in enumerate(draw_items):
            cx = pad + (i % ncols) * (cell_w + pad)
            cy = y0 + (i // ncols) * (cell_h + label_h + pad)
            try:
                with Image.open(p) as im:
                    thumb = im.convert("RGB")
                    thumb.thumbnail((cell_w, cell_h))
                sheet.paste(thumb, (cx + (cell_w - thumb.width) // 2,
                                    cy + (cell_h - thumb.height) // 2))
            except Exception:  # noqa: BLE001
                draw.rectangle([cx, cy, cx + cell_w, cy + cell_h], outline=(200, 0, 0))
            draw.text((cx, cy + cell_h + 2), label, fill=(20, 20, 20))
        rows = (len(draw_items) + ncols - 1) // ncols if draw_items else 0
        return y0 + rows * (cell_h + label_h + pad)

    width = pad + cols * (thumb_w + pad)
    comp_rows = (len(items) + cols - 1) // cols if items else 0
    cut_rows = (len(cut_items) + cols - 1) // cols if cut_items else 0
    height = (pad + 22 + comp_rows * (comp_h + label_h + pad)
              + (22 + cut_rows * (cut_h + label_h + pad) if cut_items else 0) + pad)
    sheet = Image.new("RGB", (width, height), (245, 245, 245))
    y = pad
    if items:
        y = draw_block(items, thumb_w, comp_h, cols, sheet, y,
                       f"COMPOSITES ({len(items)})")
    if cut_items:
        draw_block(cut_items, thumb_w, cut_h, cols, sheet, y,
                   f"CUTOUTS / MODEL SHEETS ({len(cut_items)})")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
    except Exception as e:  # noqa: BLE001
        return {"path": str(out), "ok": False,
                "error": f"컨택트 시트 저장 실패: {type(e).__name__}: {e}"}
    return {"path": str(out), "ok": True, "size": out.stat().st_size,
            "sheet_size": f"{width}x{height}",
            "composites": len(items), "cutouts": len(cut_items)}


def write_reports(report: dict, md_path: Path) -> Path:
    json_path = md_path.with_suffix(".json")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines = [f"# composite_qa 리포트 — {verdict}", "",
             f"- 검사 시각: {report['checked_at']}",
             f"- 최종 판정: **{verdict}** (실패 {report['fail_count']}건)", "",
             "## 합성 이미지 검사", ""]
    for c in report["composites"]:
        mark = "✅" if c["ok"] else "❌"
        lines.append(f"- {mark} `{Path(c['composite']).name}` — {c['format']} "
                     f"{c['width']}x{c['height']} {c['mode']}, {c['size']}B, "
                     f"가장자리 흰 픽셀 {c['edge_white_ratio']}, "
                     f"전체 흰 픽셀 {c['overall_white_ratio']}")
        for wmsg in c["warnings"]:
            lines.append(f"  - ⚠️ {wmsg}")
        if c["error"]:
            lines.append(f"  - 오류: {c['error']}")
    co = report.get("cutouts")
    if co:
        lines += ["", "## 인원 수 대조", "",
                  f"- 컷아웃 패턴 `{co['pattern']}` in `{co['dir']}`: "
                  f"**{co['count']}장** / 기대 {co['expected']}명 → "
                  f"{'일치' if co['ok'] else '불일치'}"]
        if co["error"]:
            lines.append(f"- 오류: {co['error']}")
    cs = report.get("contact_sheet")
    if cs:
        lines += ["", "## 컨택트 시트", ""]
        if cs.get("ok"):
            lines.append(f"- `{cs['path']}` ({cs.get('sheet_size')}, {cs.get('size')}B, "
                         f"합성 {cs.get('composites')}장 + 컷아웃 {cs.get('cutouts')}장)")
        else:
            lines.append(f"- ❌ `{cs['path']}` — {cs.get('error')}")
    if report["failures"]:
        lines += ["", "## 실패 목록", ""] + [f"- {f}" for f in report["failures"]]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return json_path


def main() -> int:
    ap = argparse.ArgumentParser(description="합성 이미지 검수: 유효성·해상도·흰 배경 잔재·인원 대조·컨택트 시트")
    ap.add_argument("composites", nargs="+", help="검사할 합성 이미지 경로(들)")
    ap.add_argument("--expected", type=int, default=None,
                    help="기대 인원 수 (컷아웃 수와 대조)")
    ap.add_argument("--cutouts-dir", default=None,
                    help="컷아웃/모델 시트 파일이 있는 디렉터리")
    ap.add_argument("--cutout-pattern", default="*-model-sheet.webp",
                    help="컷아웃 파일 패턴 (기본 *-model-sheet.webp)")
    ap.add_argument("--min-width", type=int, default=1024, help="최소 가로 px (기본 1024)")
    ap.add_argument("--min-height", type=int, default=512, help="최소 세로 px (기본 512)")
    ap.add_argument("--edge-fail", type=float, default=0.25,
                    help="가장자리 흰 픽셀 비율 실패 기준 (기본 0.25)")
    ap.add_argument("--edge-warn", type=float, default=0.10,
                    help="가장자리 흰 픽셀 비율 경고 기준 (기본 0.10)")
    ap.add_argument("--contact-sheet", default="contact_sheet.webp",
                    help="컨택트 시트 출력 경로 (기본 contact_sheet.webp, 'none'이면 생략)")
    ap.add_argument("--sheet-cols", type=int, default=6, help="컨택트 시트 열 수 (기본 6)")
    ap.add_argument("--thumb-width", type=int, default=260,
                    help="컨택트 시트 썸네일 가로 px (기본 260)")
    ap.add_argument("--no-cutouts-in-sheet", action="store_true",
                    help="컨택트 시트에 컷아웃 썸네일을 넣지 않는다")
    ap.add_argument("--report", default="composite_qa_report.md",
                    help="Markdown 리포트 경로 (.json도 함께 생성)")
    args = ap.parse_args()

    report = {"tool": "composite_qa.py",
              "checked_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
              "composites": [], "cutouts": None, "contact_sheet": None,
              "failures": []}

    for c in args.composites:
        entry = check_composite(Path(c), args.min_width, args.min_height,
                                args.edge_fail, args.edge_warn)
        report["composites"].append(entry)
        if not entry["ok"]:
            report["failures"].append(f"{Path(c).name}: {entry['error']}")

    cutout_files = []
    if args.cutouts_dir:
        co = count_cutouts(Path(args.cutouts_dir).expanduser(),
                           args.cutout_pattern, args.expected)
        report["cutouts"] = co
        cutout_files = [Path(args.cutouts_dir).expanduser() / n for n in co["files"]]
        if co["ok"] is False:
            report["failures"].append(f"인원 대조 실패: {co['error']}")
    elif args.expected is not None:
        report["failures"].append("--expected가 있으나 --cutouts-dir가 없어 인원 대조 불가")

    if args.contact_sheet.lower() != "none":
        try:
            cs = make_contact_sheet(report["composites"], cutout_files,
                                    Path(args.contact_sheet), args.sheet_cols,
                                    args.thumb_width,
                                    include_cutouts=not args.no_cutouts_in_sheet)
        except Exception as e:  # noqa: BLE001
            cs = {"path": args.contact_sheet, "ok": False,
                  "error": f"컨택트 시트 생성 실패: {type(e).__name__}: {e}"}
        report["contact_sheet"] = cs
        if not cs["ok"]:
            report["failures"].append(f"컨택트 시트 생성 실패: {cs['error']}")

    report["fail_count"] = len(report["failures"])
    report["passed"] = report["fail_count"] == 0
    json_path = write_reports(report, Path(args.report))

    verdict = "PASS" if report["passed"] else "FAIL"
    print(f"[composite_qa] {verdict} — 합성 {len(report['composites'])}장, "
          f"실패 {report['fail_count']}건")
    for c in report["composites"]:
        print(f"  {'OK ' if c['ok'] else 'FAIL'} {Path(c['composite']).name}: "
              f"{c['width']}x{c['height']} edge_white={c['edge_white_ratio']}")
    if report["cutouts"]:
        co = report["cutouts"]
        print(f"  컷아웃 {co['count']}장 / 기대 {co['expected']}명")
    if report["contact_sheet"] and report["contact_sheet"]["ok"]:
        print(f"  컨택트 시트: {report['contact_sheet']['path']}")
    for f in report["failures"]:
        print(f"  FAIL: {f}")
    print(f"[composite_qa] 리포트: {args.report} / {json_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
