#!/usr/bin/env python3
"""test_composite.py — 디자인·영상부 도구 강화 검수 복합 테스트

cutout_gate.py와 asset_manifest.py 각각 10가지 결함 변수를 하나의 복합
테스트 세트로 검사한다. 정상 케이스도 섞어 오탐이 없는지 함께 확인한다.
전부 통과해야 종료 코드 0. 하나라도 실패하면 1.

사용법: python3 test_composite.py
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

TOOL_DIR = Path(__file__).parent
PARTY_DIR = Path.home() / "workspace" / "party"
IMAGES_DIR = PARTY_DIR / "characters" / "images"
sys.path.insert(0, str(TOOL_DIR))

RESULTS = []


def check(program, var, name, ok, detail=""):
    RESULTS.append({"program": program, "var": var, "name": name,
                    "ok": bool(ok), "detail": detail})
    print(f"[{'PASS' if ok else 'FAIL'}] {program} {var} {name} — {detail}")


# ---------- 합성 컷아웃 빌더 ----------
def body(h=1000, w=500, color=150):
    a = np.zeros((h, w, 4), dtype=np.uint8)
    a[:, :, :3] = color
    a[30:170, 180:320, 3] = 255          # 머리
    a[170:940, 160:340, 3] = 255         # 몸통
    return a


def gate_codes(arr):
    from cutout_gate import check_cutout, verdict
    f, m = check_cutout(Image.fromarray(arr))
    return verdict(f), {(x["code"], x["severity"]) for x in f}, f


def run_gate_units():
    P = "cutout_gate"
    # 정상 케이스
    v, codes, _ = gate_codes(body())
    check(P, "N1", "정상 몸통 PASS(오탐 없음)", v == "PASS", f"verdict={v} codes={codes}")

    # V1 몸통 잘림
    a = body(); a[170:940, 340:500, 3] = 255
    v, codes, _ = gate_codes(a)
    check(P, "V1", "몸통 잘림 EDGE_CLIP_RIGHT FAIL",
          ("EDGE_CLIP_RIGHT", "FAIL") in codes, f"codes={codes}")

    # V2 정면·측면 중복
    a = np.zeros((1000, 900, 4), dtype=np.uint8); a[:, :, :3] = 150
    for x0 in (80, 520):
        a[40:180, x0:x0 + 160, 3] = 255
        a[180:950, x0 + 10:x0 + 150, 3] = 255
    v, codes, _ = gate_codes(a)
    check(P, "V2", "측면 중복 DUP_VIEW FAIL", ("DUP_VIEW", "FAIL") in codes, f"codes={codes}")

    # V3 흰 잔재 (프린지 + 분리 덩어리)
    v, codes, _ = gate_codes(body(color=252))
    fringe_ok = ("WHITE_FRINGE", "FAIL") in codes
    a = body(); a[600:700, 20:120, :3] = 252; a[600:700, 20:120, 3] = 255
    v2, codes2, _ = gate_codes(a)
    blob_ok = any(c == "WHITE_BLOB" for c, _ in codes2)
    check(P, "V3", "흰 잔재 WHITE_FRINGE FAIL + WHITE_BLOB 탐지",
          fringe_ok and blob_ok, f"fringe={fringe_ok} blob={blob_ok} codes2={codes2}")

    # V4 비정상 종횡비
    a = np.zeros((500, 900, 4), dtype=np.uint8); a[:, :, :3] = 150
    a[40:160, 380:520, 3] = 255; a[160:460, 360:540, 3] = 255
    v, codes, _ = gate_codes(a)
    check(P, "V4", "비정상 종횡비 ASPECT FAIL", ("ASPECT", "FAIL") in codes, f"codes={codes}")

    # V8 투명도 깨짐
    a = body(); a[:, :, 3] = 255
    v, codes, _ = gate_codes(a)
    check(P, "V8", "투명도 깨짐 ALPHA_BROKEN FAIL",
          ("ALPHA_BROKEN", "FAIL") in codes, f"codes={codes}")

    # V9 해상도 부족
    v, codes, _ = gate_codes(body(h=200, w=100)[:200, :])
    small = np.zeros((200, 100, 4), dtype=np.uint8); small[:, :, :3] = 150
    small[6:34, 36:64, 3] = 255; small[34:188, 32:68, 3] = 255
    v, codes, _ = gate_codes(small)
    check(P, "V9", "해상도 부족 LOW_RES FAIL", ("LOW_RES", "FAIL") in codes, f"codes={codes}")

    # V10 소품 머리 오탐 방지 (지팡이 장식 + 정상 몸통 -> FAIL 아님)
    a = body()
    a[0:950, 42:56, 3] = 255                       # 지팡이 기둥
    yy, xx = np.ogrid[:1000, :500]
    a[((yy - 55) ** 2 + (xx - 49) ** 2) < 55 ** 2, 3] = 255  # 장식 원
    v, codes, _ = gate_codes(a)
    check(P, "V10", "소품 머리 오탐 방지(FAIL 아님)",
          v != "FAIL" and ("DUP_VIEW", "FAIL") not in codes, f"verdict={v} codes={codes}")


def run_gate_cli():
    P = "cutout_gate"
    tmp = Path(tempfile.mkdtemp(prefix="gate-test-"))
    try:
        img = tmp / "images"; img.mkdir()
        shutil.copy(IMAGES_DIR / "ruan-model-sheet.webp", img)
        shutil.copy(IMAGES_DIR / "ruan-model-sheet.webp", img / "ruan-model-sheet-v1.webp")
        (img / "bad-model-sheet.webp").write_bytes(b"this is not a webp file")
        r = subprocess.run(
            [sys.executable, str(TOOL_DIR / "cutout_gate.py"),
             "--images-dir", str(img), "--stems", "ruan,bad,missing1",
             "--out-dir", str(tmp / "out")],
            capture_output=True, text=True)
        rep = json.loads((tmp / "out" / "cutout-gate-report.json").read_text())
        by = {x["stem"]: x for x in rep["results"]}
        def is_extract_fail(s):
            return any(f["code"] == "EXTRACT_FAIL" and f["severity"] == "FAIL"
                       for f in by.get(s, {}).get("findings", []))
        check(P, "V5", "파일 누락 EXTRACT_FAIL + 종료코드 1",
              r.returncode == 1 and is_extract_fail("missing1"),
              f"exit={r.returncode}")
        check(P, "V6", "깨진 파일 EXTRACT_FAIL",
              is_extract_fail("bad"), f"bad={by.get('bad', {}).get('verdict')}")
        check(P, "V7", "구버전 혼입 경고 출력",
              any("ruan-model-sheet-v1" in w for w in rep.get("warnings", []))
              and "WARNING" in r.stdout,
              f"warnings={rep.get('warnings')}")
        check(P, "N2", "정상 파일 오탐 없음(ruan FAIL 아님)",
              by.get("ruan", {}).get("verdict") in ("PASS", "WARN"),
              f"ruan={by.get('ruan', {}).get('verdict')}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    r = subprocess.run([sys.executable, str(TOOL_DIR / "cutout_gate.py")],
                       capture_output=True, text=True)
    rep = json.loads((TOOL_DIR / "reports" / "cutout-gate-report.json").read_text())
    check(P, "N3", "실제 62명 전원 FAIL 0 + 종료코드 0",
          r.returncode == 0 and rep["counts"]["FAIL"] == 0 and rep["counts"]["PASS"] + rep["counts"]["WARN"] == 62,
          f"exit={r.returncode} counts={rep['counts']}")


# ---------- asset_manifest ----------
def make_temp_party():
    tmp = Path(tempfile.mkdtemp(prefix="manifest-test-"))
    chars = tmp / "characters"; chars.mkdir()
    for md in (PARTY_DIR / "characters").glob("0[1-6]-*.md"):
        shutil.copy(md, chars)
    img = chars / "images"; img.mkdir()
    for p in IMAGES_DIR.glob("*-model-sheet*.webp"):
        os.symlink(p, img / p.name)
    os.symlink(PARTY_DIR / "extract_lib.py", tmp / "extract_lib.py")
    return tmp


def run_manifest(party, out, deriv=None, skip=False):
    cmd = [sys.executable, str(TOOL_DIR / "asset_manifest.py"),
           "--party-dir", str(party), "--out", str(out)]
    if skip:
        cmd.append("--skip-derivatives")
    else:
        cmd += ["--derivatives-dir", str(deriv)]
    return subprocess.run(cmd, capture_output=True, text=True)


def run_manifest_tests():
    P = "asset_manifest"
    tmp = make_temp_party()
    out, deriv = tmp / "manifest.json", tmp / "deriv"
    try:
        r = run_manifest(tmp, out, deriv)
        m = json.loads(out.read_text())
        from collections import Counter
        dist = Counter(c["dept"] for c in m["characters"])
        expect = {"지휘부": 2, "정보탐색부": 10, "코드 작성부": 10, "디자인·영상부": 10,
                  "기록·문서부": 10, "음악·콘텐츠부": 10, "운영·지원부": 10}
        check(P, "V1", "정상 명단 62명·부서 분포 정확",
              r.returncode == 0 and m["count"] == 62 and dict(dist) == expect,
              f"exit={r.returncode} dist={dict(dist)}")

        v1warn = [w for w in m["warnings"] if "구버전 혼입" in w]
        v2 = [c["stem"] for c in m["characters"] if c["approved_version"] == "v2"]
        check(P, "V2", "구버전 혼입 경고 13건 + 승인버전 v2 기록",
              len(v1warn) == 13 and len(v2) == 13 and "WARNING" in r.stdout,
              f"warn={len(v1warn)} v2={len(v2)}")

        cuts = list(deriv.glob("*-cutout.png")); faces = list(deriv.glob("*-face.png"))
        alpha_ok = True
        for p in cuts[:5]:
            a = np.asarray(Image.open(p))
            alpha_ok &= a.shape[2] == 4 and (a[:, :, 3] < 10).any()
        face_ok = all(Image.open(p).size == (512, 512) for p in faces[:5])
        check(P, "V7", "파생본 124장 + 투명도 + 얼굴 512x512",
              len(cuts) == 62 and len(faces) == 62 and alpha_ok and face_ok,
              f"cut={len(cuts)} face={len(faces)} alpha_ok={alpha_ok} face_ok={face_ok}")

        from asset_manifest import head_box
        bad = []
        for c in m["characters"]:
            cut = Image.open(deriv / f"{c['stem']}-cutout.png")
            x0, y0, x1, y1 = head_box(cut)
            cx = (x0 + x1) / 2 / cut.width
            if not (0.25 <= cx <= 0.75):
                bad.append((c["stem"], round(cx, 2)))
        check(P, "V8", "얼굴 크롭 머리 중심 정확성(전원 cx 0.25~0.75)",
              not bad, f"bad={bad}")

        meta_ok = True
        for c in m["characters"][:5]:
            p = IMAGES_DIR / Path(c["image_file"]).name
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            meta_ok &= digest == c["sha256"] and list(Image.open(p).size) == c["image_size"]
        check(P, "V9", "sha256·이미지 크기 메타 정확성", meta_ok, "표본 5명 대조")

        img = tmp / "characters" / "images"
        # V3 승인본 누락
        (img / "theo-model-sheet.webp").unlink()
        r = run_manifest(tmp, out, skip=True)
        m3 = json.loads(out.read_text())
        check(P, "V3", "승인본 누락 ERROR + 종료코드 1",
              r.returncode == 1 and any("승인본 누락" in e and "theo" in e for e in m3["errors"]),
              f"exit={r.returncode} errors={m3['errors'][:2]}")
        os.symlink(IMAGES_DIR / "theo-model-sheet.webp", img / "theo-model-sheet.webp")

        # V4 이름 매핑 없음
        sheet1 = tmp / "characters" / "01-command-info.md"
        orig = sheet1.read_text()
        sheet1.write_text(orig + "\n## 가짜캐릭터 (フェイク)\n- 소속: 정보탐색부 수집팀 / 테스트\n")
        r = run_manifest(tmp, out, skip=True)
        m4 = json.loads(out.read_text())
        check(P, "V4", "이름 매핑 없음 ERROR + 종료코드 1",
              r.returncode == 1 and any("매핑 없음" in e for e in m4["errors"]),
              f"exit={r.returncode} errors={m4['errors'][:2]}")
        sheet1.write_text(orig)

        # V5 시트에 없는 이미지
        os.symlink(IMAGES_DIR / "ruan-model-sheet.webp", img / "fakechar-model-sheet.webp")
        r = run_manifest(tmp, out, skip=True)
        m5 = json.loads(out.read_text())
        check(P, "V5", "시트에 없는 이미지 경고",
              any("시트에 없는 이미지" in w and "fakechar" in w for w in m5["warnings"]),
              f"warnings={[w for w in m5['warnings'] if 'fakechar' in w]}")
        (img / "fakechar-model-sheet.webp").unlink()

        # V6 승인본 없는 구버전
        os.symlink(IMAGES_DIR / "ruan-model-sheet.webp", img / "orphan-model-sheet-v1.webp")
        r = run_manifest(tmp, out, skip=True)
        m6 = json.loads(out.read_text())
        check(P, "V6", "승인본 없는 구버전 경고",
              any("승인본 없는 구버전" in w and "orphan" in w for w in m6["warnings"]),
              f"warnings={[w for w in m6['warnings'] if 'orphan' in w]}")
        (img / "orphan-model-sheet-v1.webp").unlink()

        # V10 깨진 승인본
        (img / "bibi-model-sheet.webp").unlink()
        (img / "bibi-model-sheet.webp").write_bytes(b"corrupt")
        r = run_manifest(tmp, out, skip=True)
        m10 = json.loads(out.read_text())
        check(P, "V10", "깨진 승인본 ERROR 기록 + 명단 생성 유지(61명)",
              r.returncode == 1 and any("손상" in e and "bibi" in e for e in m10["errors"])
              and m10["count"] == 61,
              f"exit={r.returncode} count={m10['count']} errors={m10['errors'][:2]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    print("=== cutout_gate 복합 테스트 ===")
    run_gate_units()
    run_gate_cli()
    print("\n=== asset_manifest 복합 테스트 ===")
    run_manifest_tests()
    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    print(f"\n결과: {passed}/{total} 통과")
    for prog in ("cutout_gate", "asset_manifest"):
        sub = [r for r in RESULTS if r["program"] == prog]
        print(f"  {prog}: {sum(1 for r in sub if r['ok'])}/{len(sub)}")
    failed = [r for r in RESULTS if not r["ok"]]
    if failed:
        print("실패 항목:", [(r["program"], r["var"]) for r in failed])
        return 1
    print("복합 테스트 전체 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
