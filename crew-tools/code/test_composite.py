#!/usr/bin/env python3
"""test_composite.py — 루루 크루 코드 작성부 강화 검수 프로토콜 (비전검사기 방식).

code_gate.py와 composite_qa.py 각각에 테스트 변수 10가지를 정하고,
결함 케이스와 정상 케이스를 섞은 복합 문제(테스트 세트)를 한 번의 실행으로
전부 걸러내는지 검사한다. 정상 전용 실행도 함께 돌려 오탐이 없는지 확인한다.

- 변수 20개(도구별 10개) 전부 정확히 잡아내면 통과(종료 코드 0).
- 하나라도 놓치거나 오탐하면 불가(종료 코드 1). 도구를 강화한 뒤 전체를 다시 검사한다.
- 픽스처는 실행 시 tests/fixtures/ 아래에 결정적으로 생성된다(재검사 가능).
- 실행 산출물(리포트·컨택트 시트·요약)은 tests/out_composite/ 아래에 남는다.

사용법:
  cd ~/workspace/crew-tools/code
  python3 test_composite.py

변수 목록
  code_gate.py
    G1  문법 오류 스크립트
    G2  존재하지 않는 스크립트
    G3  실행 실패 (종료 코드 3 != 기대 0)
    G4  실행 타임아웃 (sleep 30 > timeout 2)
    G5  출력 파일 없음
    G6  빈 출력 (0바이트 파일 + 공백만 있는 텍스트)
    G7  확장자 위조 (PNG 바이트를 .webp로 저장)
    G8  깨진 JSON
    G9  깨진 이미지 (절단된 JPEG + 절단된 WEBP)
    G10 정상 통과 (정상 스크립트 + 정상 출력 3종, 기대 종료 코드 일치 포함)
  composite_qa.py
    C1  흰 배경 잔재 (순백 255 + 근백색 246)
    C2  투명 알파 잔재 (가장자리 투명한 RGBA 합성본)
    C3  경고 구간 (가장자리 흰 픽셀 약 14% -> 경고만, 판정은 통과)
    C4  깨진/위조 이미지 (절단 WEBP + 텍스트 위장 + PNG를 .webp로 위조)
    C5  해상도 부족 (320x200 < 1024x512)
    C6  없는 파일
    C7  0바이트 파일
    C8  인원 수 불일치 (기대 62 vs 컷아웃 61)
    C9  컨택트 시트 저장 실패 시 크래시 없이 FAIL + 리포트 유지
    C10 정상 통과 (실제 62명 단체샷 + 부서 단체샷 6장 + 불투명 RGBA,
        인원 62 일치, 컨택트 시트 생성)
"""
import json
import random
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

BASE = Path(__file__).resolve().parent
FIX = BASE / "tests" / "fixtures"
OUT = BASE / "tests" / "out_composite"
REAL_IMAGES = Path.home() / "workspace" / "party" / "characters" / "images"
GROUP62 = REAL_IMAGES / "lulu-crew-group-photo-62.webp"
DEPT_PHOTOS = [REAL_IMAGES / f"dept-{d}-group-photo.webp"
               for d in ("code", "design", "info", "music", "ops", "records")]

RESULTS = []  # (tool, var_id, name, passed, detail)


def record(tool, var_id, name, passed, detail):
    RESULTS.append({"tool": tool, "id": var_id, "name": name,
                    "passed": bool(passed), "detail": detail})


# ---------------------------------------------------------------- fixtures
def build_fixtures() -> None:
    FIX.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    (FIX / "fx_bad_syntax.py").write_text(
        '"""문법 오류 픽스처."""\n\n\ndef broken(:\n    print("x"\n', encoding="utf-8")
    (FIX / "fx_runtime_fail.py").write_text(
        '"""실행 실패 픽스처."""\nimport sys\nprint("실패", file=sys.stderr)\nsys.exit(3)\n',
        encoding="utf-8")
    (FIX / "fx_timeout.py").write_text(
        '"""타임아웃 픽스처."""\nimport time\ntime.sleep(30)\n', encoding="utf-8")
    (FIX / "fx_ok.py").write_text(
        '"""정상 픽스처: webp/json/md 출력을 만든다."""\n'
        "import argparse, json\nfrom pathlib import Path\nfrom PIL import Image\n\n"
        "def main():\n"
        "    ap = argparse.ArgumentParser(); ap.add_argument('--outdir', default='.')\n"
        "    a = ap.parse_args(); d = Path(a.outdir); d.mkdir(parents=True, exist_ok=True)\n"
        "    Image.new('RGB', (640, 400), (30, 90, 160)).save(d / 'ok_output.webp')\n"
        "    (d / 'ok_output.json').write_text(json.dumps({'status': 'ok'}), encoding='utf-8')\n"
        "    (d / 'ok_output.md').write_text('# 정상 출력\\n', encoding='utf-8')\n"
        "    print('fx_ok 완료')\n\n"
        "if __name__ == '__main__':\n    main()\n", encoding="utf-8")

    (FIX / "fx_empty.json").write_bytes(b"")
    (FIX / "fx_whitespace.md").write_text("   \n\n  \t\n", encoding="utf-8")
    (FIX / "fx_broken.json").write_text('{"a": 1, "b": ', encoding="utf-8")
    (FIX / "fx_zero.webp").write_bytes(b"")
    (FIX / "fx_text.webp").write_text("이것은 이미지가 아니다\n", encoding="utf-8")

    # 확장자 위조: PNG 바이트를 .webp로 (해상도는 충분하게 1600x900)
    spoof = Image.new("RGB", (1600, 900), (30, 90, 160))
    spoof.save(FIX / "fx_spoofed.webp", format="PNG")
    spoof.save(FIX / "fx_cspoof.webp", format="PNG")

    # 절단된 JPEG: verify()는 통과하지만 load()에서 실패하는 케이스
    grad = Image.new("RGB", (800, 600))
    px = grad.load()
    for y in range(600):
        for x in range(800):
            px[x, y] = ((x * 7 + y) % 256, (y * 5) % 256, (x + y) % 256)
    grad.save(FIX / "fx_valid.jpg", quality=92)
    jpg = (FIX / "fx_valid.jpg").read_bytes()
    (FIX / "fx_truncated.jpg").write_bytes(jpg[: int(len(jpg) * 0.55)])

    # 절단된 WEBP: 노이즈 이미지(고엔트로피)를 잘라 디코더가 실패하게 한다
    rng = random.Random(42)
    noise = Image.new("RGB", (800, 600))
    npx = noise.load()
    for y in range(600):
        for x in range(800):
            npx[x, y] = (rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255))
    noise.save(FIX / "fx_valid.webp", lossless=True)
    webp = (FIX / "fx_valid.webp").read_bytes()
    (FIX / "fx_truncated.webp").write_bytes(webp[: int(len(webp) * 0.4)])
    (FIX / "fx_ctrunc.webp").write_bytes(webp[: int(len(webp) * 0.4)])

    # 흰 배경 잔재: 순백 / 근백색(246) 배경 + 가운데 어두운 사각형
    for name, bg in (("fx_white.webp", (255, 255, 255)), ("fx_white246.webp", (246, 246, 246))):
        im = Image.new("RGB", (1600, 900), bg)
        ImageDraw.Draw(im).rectangle([500, 300, 1100, 600], fill=(30, 90, 160))
        im.save(FIX / name)

    # 투명 알파 잔재: 가장자리 투명, 가운데만 불투명
    rgba = Image.new("RGBA", (1600, 900), (0, 0, 0, 0))
    ImageDraw.Draw(rgba).rectangle([400, 225, 1200, 675], fill=(30, 90, 160, 255))
    rgba.save(FIX / "fx_transparent.webp")
    # 불투명 RGBA (정상 케이스: 알파 채널이 있어도 전부 불투명하면 통과해야 한다)
    Image.new("RGBA", (1600, 900), (30, 90, 160, 255)).save(FIX / "fx_opaque_rgba.webp")

    # 경고 구간: 어두운 배경 + 맨 위 4행 흰색 -> 가장자리 흰 비율 약 14%
    warn = Image.new("RGB", (1600, 900), (30, 90, 160))
    ImageDraw.Draw(warn).rectangle([0, 0, 1599, 3], fill=(255, 255, 255))
    warn.save(FIX / "fx_warn.webp")

    # 해상도 부족
    Image.new("RGB", (320, 200), (30, 90, 160)).save(FIX / "fx_small.webp")

    # 컷아웃 61장 디렉터리 (기대 62와 불일치)
    cut61 = FIX / "cutouts61"
    cut61.mkdir(parents=True, exist_ok=True)
    for i in range(1, 62):
        p = cut61 / f"member{i:02d}-model-sheet.webp"
        if not p.exists():
            Image.new("RGB", (64, 64), (30, 90, 160)).save(p)


# ---------------------------------------------------------------- helpers
def run_tool(argv):
    p = subprocess.run([sys.executable, *argv], capture_output=True, text=True)
    return p.returncode, (p.stdout + p.stderr).strip()


def load_report(md_path: Path):
    jp = md_path.with_suffix(".json")
    if not jp.is_file():
        return None
    try:
        return json.loads(jp.read_text(encoding="utf-8"))
    except Exception:
        return None


def by_basename(entries, key):
    return {Path(e[key]).name: e for e in entries}


# ---------------------------------------------------------------- code_gate
def test_code_gate():
    gate = str(BASE / "code_gate.py")
    mixed_out = OUT / "gate_mixed_out"
    report_md = OUT / "gate_mixed_report.md"
    code, out = run_tool([
        gate,
        str(FIX / "fx_bad_syntax.py"),
        str(FIX / "fx_missing_script.py"),          # G2: 없는 스크립트 (생성하지 않음)
        str(FIX / "fx_runtime_fail.py"),
        str(FIX / "fx_timeout.py"),
        str(FIX / "fx_ok.py"),
        "--run", "--run-args", f"--outdir {mixed_out}", "--timeout", "2",
        "--output", str(OUT / "fx_missing_output.webp"),   # G5: 없는 출력
        "--output", str(FIX / "fx_empty.json"),
        "--output", str(FIX / "fx_whitespace.md"),
        "--output", str(FIX / "fx_spoofed.webp"),
        "--output", str(FIX / "fx_broken.json"),
        "--output", str(FIX / "fx_truncated.jpg"),
        "--output", str(FIX / "fx_truncated.webp"),
        "--output", str(mixed_out / "ok_output.webp"),
        "--output", str(mixed_out / "ok_output.json"),
        "--output", str(mixed_out / "ok_output.md"),
        "--report", str(report_md),
    ])
    rep = load_report(report_md)
    if rep is None:
        for vid, name in [("G1", "문법 오류"), ("G2", "없는 스크립트"), ("G3", "실행 실패"),
                          ("G4", "타임아웃"), ("G5", "출력 없음"), ("G6", "빈 출력"),
                          ("G7", "확장자 위조"), ("G8", "깨진 JSON"), ("G9", "깨진 이미지"),
                          ("G10", "정상 통과")]:
            record("code_gate", vid, name, False, f"복합 실행 리포트 없음 (종료 코드 {code})")
        return
    scripts = by_basename(rep["scripts"], "script")
    outputs = by_basename(rep["outputs"], "output")

    s = scripts.get("fx_bad_syntax.py", {})
    record("code_gate", "G1", "문법 오류 스크립트", s.get("syntax_ok") is False,
           f"syntax_ok={s.get('syntax_ok')}")
    s = scripts.get("fx_missing_script.py", {})
    record("code_gate", "G2", "존재하지 않는 스크립트", s.get("exists") is False,
           f"exists={s.get('exists')}")
    s = scripts.get("fx_runtime_fail.py", {})
    run = s.get("run") or {}
    record("code_gate", "G3", "실행 실패 (종료 코드 3)", run.get("ok") is False and run.get("exit_code") == 3,
           f"exit_code={run.get('exit_code')}, ok={run.get('ok')}")
    s = scripts.get("fx_timeout.py", {})
    run = s.get("run") or {}
    record("code_gate", "G4", "실행 타임아웃", run.get("ok") is False and "타임아웃" in (run.get("error") or ""),
           f"error={run.get('error')}")
    o = outputs.get("fx_missing_output.webp", {})
    record("code_gate", "G5", "출력 파일 없음", o.get("exists") is False and o.get("ok") is False,
           f"exists={o.get('exists')}")
    e1 = outputs.get("fx_empty.json", {})
    e2 = outputs.get("fx_whitespace.md", {})
    record("code_gate", "G6", "빈 출력 (0바이트 + 공백 텍스트)",
           e1.get("ok") is False and e2.get("ok") is False,
           f"empty.ok={e1.get('ok')}, whitespace.ok={e2.get('ok')}")
    o = outputs.get("fx_spoofed.webp", {})
    record("code_gate", "G7", "확장자 위조 (PNG->.webp)", o.get("ok") is False,
           f"format={o.get('format')}, ok={o.get('ok')}")
    o = outputs.get("fx_broken.json", {})
    record("code_gate", "G8", "깨진 JSON", o.get("ok") is False, f"ok={o.get('ok')}")
    j = outputs.get("fx_truncated.jpg", {})
    w = outputs.get("fx_truncated.webp", {})
    record("code_gate", "G9", "깨진 이미지 (절단 JPEG + 절단 WEBP)",
           j.get("ok") is False and w.get("ok") is False,
           f"jpg.ok={j.get('ok')}, webp.ok={w.get('ok')}")

    # G10: 복합 실행 안의 정상 케이스 + 정상 전용 실행 + 기대 종료 코드 일치 실행
    ok_run = (scripts.get("fx_ok.py", {}).get("run") or {}).get("ok") is True
    ok_outs = all(outputs.get(n, {}).get("ok") is True
                  for n in ("ok_output.webp", "ok_output.json", "ok_output.md"))
    normal_out = OUT / "gate_normal_out"
    ncode, _ = run_tool([
        gate, str(FIX / "fx_ok.py"), "--run",
        "--run-args", f"--outdir {normal_out}",
        "--output", str(normal_out / "ok_output.webp"),
        "--output", str(normal_out / "ok_output.json"),
        "--output", str(normal_out / "ok_output.md"),
        "--report", str(OUT / "gate_normal_report.md"),
    ])
    ecode, _ = run_tool([
        gate, str(FIX / "fx_runtime_fail.py"), "--run", "--expect-exit", "3",
        "--report", str(OUT / "gate_expect_exit_report.md"),
    ])
    record("code_gate", "G10", "정상 통과 (오탐 없음)",
           ok_run and ok_outs and ncode == 0 and ecode == 0 and code == 1,
           f"복합내 정상 실행={ok_run}, 정상 출력={ok_outs}, 정상 전용 종료={ncode}, "
           f"기대 종료 코드 일치 종료={ecode}, 복합 종료={code}")


# ---------------------------------------------------------------- composite_qa
def test_composite_qa():
    qa = str(BASE / "composite_qa.py")
    report_md = OUT / "comp_mixed_report.md"
    code, out = run_tool([
        qa,
        str(FIX / "fx_white.webp"),
        str(FIX / "fx_white246.webp"),
        str(FIX / "fx_transparent.webp"),
        str(FIX / "fx_warn.webp"),
        str(FIX / "fx_ctrunc.webp"),
        str(FIX / "fx_text.webp"),
        str(FIX / "fx_cspoof.webp"),
        str(FIX / "fx_small.webp"),
        str(FIX / "fx_missing_comp.webp"),          # C6: 없는 파일 (생성하지 않음)
        str(FIX / "fx_zero.webp"),
        str(GROUP62),
        str(DEPT_PHOTOS[0]),
        "--expected", "62",
        "--cutouts-dir", str(FIX / "cutouts61"),
        "--contact-sheet", str(OUT / "comp_mixed_sheet.webp"),
        "--report", str(report_md),
    ])
    rep = load_report(report_md)
    if rep is None:
        for vid, name in [("C1", "흰 배경 잔재"), ("C2", "투명 알파 잔재"), ("C3", "경고 구간"),
                          ("C4", "깨진/위조 이미지"), ("C5", "해상도 부족"), ("C6", "없는 파일"),
                          ("C7", "0바이트 파일"), ("C8", "인원 수 불일치"),
                          ("C9", "시트 저장 실패 처리"), ("C10", "정상 통과")]:
            record("composite_qa", vid, name, False, f"복합 실행 리포트 없음 (종료 코드 {code})")
        return
    comps = by_basename(rep["composites"], "composite")

    w1 = comps.get("fx_white.webp", {})
    w2 = comps.get("fx_white246.webp", {})
    record("composite_qa", "C1", "흰 배경 잔재 (순백 + 근백색 246)",
           w1.get("ok") is False and w2.get("ok") is False,
           f"255 edge={w1.get('edge_white_ratio')}, 246 edge={w2.get('edge_white_ratio')}")
    t = comps.get("fx_transparent.webp", {})
    record("composite_qa", "C2", "투명 알파 잔재", t.get("ok") is False,
           f"ok={t.get('ok')}, edge_transparent={t.get('edge_transparent_ratio')}")
    wn = comps.get("fx_warn.webp", {})
    record("composite_qa", "C3", "경고 구간 (경고만, 판정 통과)",
           wn.get("ok") is True and len(wn.get("warnings") or []) > 0,
           f"edge={wn.get('edge_white_ratio')}, warnings={len(wn.get('warnings') or [])}")
    b1 = comps.get("fx_ctrunc.webp", {})
    b2 = comps.get("fx_text.webp", {})
    b3 = comps.get("fx_cspoof.webp", {})
    record("composite_qa", "C4", "깨진/위조 이미지 (절단 + 텍스트 + PNG 위조)",
           b1.get("ok") is False and b2.get("ok") is False and b3.get("ok") is False,
           f"절단 ok={b1.get('ok')}, 텍스트 ok={b2.get('ok')}, 위조 ok={b3.get('ok')} (format={b3.get('format')})")
    sm = comps.get("fx_small.webp", {})
    record("composite_qa", "C5", "해상도 부족", sm.get("ok") is False,
           f"{sm.get('width')}x{sm.get('height')}, ok={sm.get('ok')}")
    ms = comps.get("fx_missing_comp.webp", {})
    record("composite_qa", "C6", "없는 파일", ms.get("exists") is False and ms.get("ok") is False,
           f"exists={ms.get('exists')}")
    z = comps.get("fx_zero.webp", {})
    record("composite_qa", "C7", "0바이트 파일", z.get("ok") is False, f"ok={z.get('ok')}")
    co = rep.get("cutouts") or {}
    record("composite_qa", "C8", "인원 수 불일치 (62 vs 61)",
           co.get("ok") is False and co.get("count") == 61,
           f"count={co.get('count')}, ok={co.get('ok')}")

    # C9: 컨택트 시트 저장 불가(디렉터리 경로) -> 크래시 없이 FAIL + 리포트
    sf_md = OUT / "comp_sheetfail_report.md"
    sf_code, _ = run_tool([
        qa, str(GROUP62),
        "--contact-sheet", str(FIX),               # 디렉터리: 저장 불가
        "--report", str(sf_md),
    ])
    sf_rep = load_report(sf_md)
    sf_cs = (sf_rep or {}).get("contact_sheet") or {}
    record("composite_qa", "C9", "컨택트 시트 저장 실패 처리",
           sf_code == 1 and sf_rep is not None and sf_cs.get("ok") is False,
           f"종료={sf_code}, 리포트 존재={sf_rep is not None}, sheet.ok={sf_cs.get('ok')}")

    # C10: 복합 실행 안의 실자산 통과 + 정상 전용 실행(단체샷 7장 + 불투명 RGBA, 인원 62, 시트)
    mixed_real_ok = (comps.get(GROUP62.name, {}).get("ok") is True
                     and comps.get(DEPT_PHOTOS[0].name, {}).get("ok") is True
                     and (rep.get("contact_sheet") or {}).get("ok") is True)
    n_md = OUT / "comp_normal_report.md"
    n_sheet = OUT / "comp_normal_sheet.webp"
    ncode, _ = run_tool([
        qa, str(GROUP62), *[str(p) for p in DEPT_PHOTOS], str(FIX / "fx_opaque_rgba.webp"),
        "--expected", "62", "--cutouts-dir", str(REAL_IMAGES),
        "--contact-sheet", str(n_sheet),
        "--report", str(n_md),
    ])
    nrep = load_report(n_md) or {}
    n_all_ok = bool(nrep.get("composites")) and all(c.get("ok") for c in nrep["composites"])
    n_count_ok = (nrep.get("cutouts") or {}).get("ok") is True
    sheet_ok = False
    if n_sheet.is_file():
        try:
            with Image.open(n_sheet) as im:
                im.verify()
            with Image.open(n_sheet) as im:
                im.load()
            sheet_ok = True
        except Exception:
            sheet_ok = False
    record("composite_qa", "C10", "정상 통과 (실자산 + 인원 일치 + 시트 생성)",
           mixed_real_ok and ncode == 0 and n_all_ok and n_count_ok and sheet_ok and code == 1,
           f"복합내 실자산={mixed_real_ok}, 정상 전용 종료={ncode}, 전원 ok={n_all_ok}, "
           f"인원 일치={n_count_ok}, 시트 유효={sheet_ok}, 복합 종료={code}")


# ---------------------------------------------------------------- main
def main() -> int:
    build_fixtures()
    test_code_gate()
    test_composite_qa()

    print("=" * 72)
    print("강화 검수 프로토콜 — 복합 테스트 결과")
    print("=" * 72)
    for tool in ("code_gate", "composite_qa"):
        print(f"\n[{tool}]")
        for r in RESULTS:
            if r["tool"] != tool:
                continue
            mark = "PASS" if r["passed"] else "FAIL"
            print(f"  [{mark}] {r['id']:<4} {r['name']:<38} {r['detail']}")
    passed = sum(1 for r in RESULTS if r["passed"])
    total = len(RESULTS)
    verdict = "통과" if passed == total else "불가"
    print(f"\n최종 판정: {verdict} — 변수 {passed}/{total} 통과")
    summary = {"passed": passed, "total": total, "verdict": verdict, "results": RESULTS}
    (OUT / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"요약: {OUT / 'summary.json'}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
