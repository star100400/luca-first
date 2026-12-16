#!/usr/bin/env python3
"""asset_manifest.py — 루루 크루 캐릭터 에셋 명단 + 파생본 생성기 (디자인·영상부)

캐릭터 시트(01~06 .md)에서 이름·부서를 읽어 62명 에셋 명단(manifest.json)을 만들고,
파생본(투명 컷아웃 PNG, 얼굴 크롭 PNG)을 derivatives/ 폴더에 자동 생성한다.

규칙
  - 승인본 이미지는 <stem>-model-sheet.webp. 같은 stem의 -v1 파일이 함께 있으면
    승인 버전은 v2로 기록하고, 구버전 혼입 경고를 출력한다.
  - 승인본이 없거나 시트-이미지 매핑이 깨지면 오류로 보고한다.

종료 코드: 0 = 정상(경고 있어도 0), 1 = 승인본 누락·매핑 오류, 2 = 실행 오류

사용법:
  python3 asset_manifest.py
  python3 asset_manifest.py --skip-derivatives
  python3 asset_manifest.py --stems bibi,luca --out ./manifest.json
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage

DEFAULT_PARTY_DIR = Path.home() / "workspace" / "party"
TOOL_DIR = Path(__file__).parent
FACE_SIZE = 512

# 한글 이름 -> 이미지 stem (이미지 파일명 규칙에서 도출한 고정 매핑)
STEM_MAP = {
    "루안": "ruan", "루카": "luca",
    "테오": "theo", "라온": "raon", "다온": "daon", "세온": "seon", "지온": "jion",
    "가온": "gaon", "한결": "hangyeol", "유나": "yuna", "도윤": "doyun", "서아": "seoa",
    "미로": "miro", "재인": "jaein", "시우": "siu", "연우": "yeonwoo", "하준": "hajun",
    "단우": "danwoo", "준서": "junseo", "이안": "ian", "현우": "hyunwoo", "지호": "jiho",
    "비비": "bibi", "루나": "luna", "하늘": "haneul", "민서": "minseo", "지민": "jimin",
    "채원": "chaewon", "동현": "donghyun", "수아": "sua", "건우": "geonwoo", "예린": "yerin",
    "해온": "haeon", "온유": "onyu", "지아": "jia", "태민": "taemin", "소율": "soyul",
    "다은": "daeun", "준혁": "junhyuk", "아린": "arin", "경민": "gyeongmin", "혜원": "hyewon",
    "리라": "lira", "가율": "gayul", "선우": "seonwoo", "해린": "haerin", "정민": "jeongmin",
    "보미": "bomi", "시현": "sihyun", "나래": "narae", "우진": "woojin", "다솜": "dasom",
    "소라": "sora", "유정": "yujeong", "민재": "minjae", "서연": "seoyeon", "준영": "junyoung",
    "강민": "gangmin", "현서": "hyeonseo", "도현": "dohyun", "나윤": "nayun", "재민": "jaemin",
}

HEADING_RE = re.compile(r"^##\s+(.+?)\s*\(")
AFFIL_RE = re.compile(r"^-\s*소속:\s*(.+)$")


def parse_sheets(chars_dir):
    """시트 01~06에서 [{name, affiliation, dept, sheet_file}] 추출."""
    entries = []
    for sheet in sorted(chars_dir.glob("0[1-6]-*.md")):
        current = None
        for line in sheet.read_text(encoding="utf-8").splitlines():
            m = HEADING_RE.match(line)
            if m:
                current = {"name": m.group(1).strip(), "sheet_file": sheet.name,
                           "affiliation": "", "dept": ""}
                entries.append(current)
                continue
            m = AFFIL_RE.match(line)
            if m and current is not None and not current["affiliation"]:
                current["affiliation"] = m.group(1).strip()
                # "코드 작성부 설계팀 / ..." -> "코드 작성부" (팀 접미 토큰 제거)
                tokens = current["affiliation"].split("/")[0].strip().split()
                if tokens and tokens[-1].endswith("팀"):
                    tokens = tokens[:-1]
                current["dept"] = " ".join(tokens)
    return entries


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def head_box(cutout):
    """컷아웃에서 얼굴 크롭 박스 (x0, y0, x1, y1)를 계산한다.

    상단 밴드에서 머리 컴포넌트를 고른다. 지팡이 장식 같은 소품은 상단에
    닿아 있어도 머리 높이 구간(2~12%)에서 차지하는 면적이 작으므로,
    그 구간의 면적이 가장 큰 컴포넌트를 머리로 본다.
    둥근 마스코트형(본체 높이가 전체의 60% 미만)은 본체 전체를 얼굴로 본다.
    """
    arr = np.asarray(cutout)
    m = arr[:, :, 3] > 128
    h, w = m.shape
    lab, n = ndimage.label(m)
    if n == 0:
        return (0, 0, w, min(h, w))
    sizes = ndimage.sum(m, lab, range(1, n + 1))
    main = int(np.argmax(sizes)) + 1
    msl = ndimage.find_objects(lab)[main - 1]
    main_h = msl[0].stop - msl[0].start
    if main_h < 0.6 * h:  # 마스코트형: 본체 자체가 얼굴
        pad = int(0.06 * max(msl[1].stop - msl[1].start, main_h))
        return (max(0, msl[1].start - pad), max(0, msl[0].start - pad),
                min(w, msl[1].stop + pad), min(h, msl[0].stop + pad))

    band_h = max(1, int(h * 0.16))
    blab, bn = ndimage.label(m[:band_h, :])
    r0, r1 = int(h * 0.02), max(int(h * 0.12), int(h * 0.02) + 1)
    best, best_id, best_score = None, 0, -1
    for i, sl in enumerate(ndimage.find_objects(blab), start=1):
        if sl is None:
            continue
        score = int((blab[r0:r1, :] == i).sum())
        cx = (sl[1].start + sl[1].stop) / 2
        if 0.15 * w <= cx <= 0.85 * w and score > best_score:
            best, best_id, best_score = sl, i, score
    if best is None:
        best_id = int(np.argmax(ndimage.sum(m[:band_h, :], blab, range(1, bn + 1)))) + 1
        best = ndimage.find_objects(blab)[best_id - 1]
    # 머리 구간(2~12%)에서 선택 컴포넌트의 x 범위·무게중심 계산
    ys, xs = np.nonzero(blab[r0:r1, :] == best_id)
    if len(xs) == 0:
        xs = np.array([(best[1].start + best[1].stop) // 2])
    head_cx = float(xs.mean())
    head_w = max(int(xs.max() - xs.min() + 1), 1)
    side = max(2.4 * head_w, 0.22 * h)
    side = min(side, w, h)
    cx, cy = head_cx, best[0].start + side * 0.42
    x0 = int(max(0, min(w - side, cx - side / 2)))
    y0 = int(max(0, min(h - side, cy - side / 2)))
    return (x0, y0, int(x0 + side), int(y0 + side))


def face_crop(cutout):
    """512x512 얼굴 크롭 생성. (이미지, 사용한 박스) 반환."""
    box = head_box(cutout)
    crop = cutout.crop(box)
    canvas = Image.new("RGBA", (FACE_SIZE, FACE_SIZE), (0, 0, 0, 0))
    crop.thumbnail((FACE_SIZE, FACE_SIZE), Image.LANCZOS)
    canvas.paste(crop, ((FACE_SIZE - crop.width) // 2, (FACE_SIZE - crop.height) // 2), crop)
    return canvas, box


def main():
    ap = argparse.ArgumentParser(description="캐릭터 에셋 명단 + 파생본 생성")
    ap.add_argument("--party-dir", type=Path, default=DEFAULT_PARTY_DIR)
    ap.add_argument("--out", type=Path, default=TOOL_DIR / "manifest.json")
    ap.add_argument("--derivatives-dir", type=Path, default=TOOL_DIR / "derivatives")
    ap.add_argument("--skip-derivatives", action="store_true", help="파생본 생성 생략")
    ap.add_argument("--stems", default=None, help="대상 stem 쉼표 목록 (기본: 전원)")
    args = ap.parse_args()

    chars_dir = args.party_dir / "characters"
    images_dir = chars_dir / "images"
    if not images_dir.is_dir():
        print(f"ERROR: 이미지 디렉터리 없음: {images_dir}", file=sys.stderr)
        return 2

    sheets = parse_sheets(chars_dir)
    if not sheets:
        print("ERROR: 캐릭터 시트에서 항목을 찾지 못함", file=sys.stderr)
        return 2

    extract_front = None
    if not args.skip_derivatives:
        sys.path.insert(0, str(args.party_dir))
        try:
            import extract_lib
            extract_lib.IMG = str(images_dir)
            extract_front = extract_lib.extract_front
        except ImportError as e:
            print(f"ERROR: extract_lib import 실패: {e}", file=sys.stderr)
            return 2
        args.derivatives_dir.mkdir(parents=True, exist_ok=True)

    want = None
    if args.stems:
        want = {s.strip() for s in args.stems.split(",") if s.strip()}

    warnings, errors, characters = [], [], []
    seen_stems = set()
    for e in sheets:
        stem = STEM_MAP.get(e["name"])
        if stem is None:
            errors.append(f"이름 매핑 없음: {e['name']} ({e['sheet_file']})")
            continue
        if want is not None and stem not in want:
            continue
        seen_stems.add(stem)
        approved = images_dir / f"{stem}-model-sheet.webp"
        old = images_dir / f"{stem}-model-sheet-v1.webp"
        superseded = []
        if old.exists():
            superseded.append(old.name)
            warnings.append(f"구버전 혼입: {old.name} (승인본 {approved.name} 사용)")
        if not approved.exists():
            errors.append(f"승인본 누락: {e['name']}({stem}) — {approved.name} 없음")
            continue
        try:
            with Image.open(approved) as im:
                im.verify()
            with Image.open(approved) as im:
                size = list(im.size)
            digest = sha256_of(approved)
        except Exception as ex:
            errors.append(f"이미지 파일 손상: {e['name']}({stem}) — {ex}")
            continue
        rec = {
            "stem": stem,
            "name": e["name"],
            "dept": e["dept"],
            "affiliation": e["affiliation"],
            "sheet_file": f"characters/{e['sheet_file']}",
            "image_file": f"characters/images/{approved.name}",
            "image_size": size,
            "approved_version": "v2" if superseded else "v1",
            "superseded_files": superseded,
            "sha256": digest,
            "derivatives": None,
        }
        if extract_front is not None:
            try:
                cut = extract_front(stem)
                cut_path = args.derivatives_dir / f"{stem}-cutout.png"
                face_path = args.derivatives_dir / f"{stem}-face.png"
                cut.save(cut_path)
                face_im, box = face_crop(cut)
                face_im.save(face_path)
                def rel(p):
                    try:
                        return str(p.relative_to(TOOL_DIR))
                    except ValueError:
                        return str(p)
                rec["derivatives"] = {
                    "cutout": rel(cut_path),
                    "face": rel(face_path),
                    "cutout_size": list(cut.size),
                    "face_box": list(box),
                }
            except Exception as ex:
                errors.append(f"파생본 생성 실패: {stem} — {ex}")
        characters.append(rec)

    # 시트에 없는 이미지 stem 점검
    image_stems = {p.name[: -len("-model-sheet.webp")]
                   for p in images_dir.glob("*-model-sheet.webp")}
    for stem in sorted(image_stems - {STEM_MAP.get(e["name"]) for e in sheets}):
        warnings.append(f"시트에 없는 이미지: {stem}-model-sheet.webp")
    stray_v1 = sorted(p.name for p in images_dir.glob("*-model-sheet-v1.webp")
                      if not (images_dir / p.name.replace("-v1.webp", ".webp")).exists())
    for name in stray_v1:
        warnings.append(f"승인본 없는 구버전 파일: {name}")

    generated_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    manifest = {
        "generated_at": generated_at,
        "count": len(characters),
        "warnings": warnings,
        "errors": errors,
        "characters": characters,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    for wmsg in warnings:
        print(f"WARNING: {wmsg}")
    for emsg in errors:
        print(f"ERROR: {emsg}", file=sys.stderr)
    deriv = sum(1 for c in characters if c["derivatives"])
    print(f"명단 {len(characters)}명 기록 → {args.out}")
    if not args.skip_derivatives:
        print(f"파생본: 컷아웃 {deriv}장 + 얼굴 크롭 {deriv}장 → {args.derivatives_dir}")
    print(f"경고 {len(warnings)}건 / 오류 {len(errors)}건")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
