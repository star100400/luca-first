#!/usr/bin/env python3
"""test_composite.py — 가사-멜로디 윤곽 스케치보드 강화 검수 복합 검사.

변수 10종을 하나의 복합 문제로 만들어 한 번에 전부 검사한다.
하나라도 실패하면 기능 강화 후 전체 재검사 (차수는 --round 로 표기).

실행: python3 test_composite.py [--round N]
종료 코드: 0=전부 통과, 1=하나 이상 실패
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import sketchboard as sb

HERE = Path(__file__).parent
SAMPLE = (HERE / "samples" / "sample_lyrics.txt").read_text(encoding="utf-8")


def v01_syllable_accuracy():
    cases = {
        "안녕 세상아": 5,
        "사랑해요": 4,
        "별빛 원정대 함께 가자": 9,
        "hello world": 3,
        "오늘도 shine": 4,
        "beautiful melody": 6,
        "낯선 세계 문이 열리고 있어": 11,
    }
    bad = {k: (sb.count_syllables(k), v) for k, v in cases.items() if sb.count_syllables(k) != v}
    return (not bad), f"대조 {len(cases)}건, 불일치: {bad or '없음'}"


def v02_line_length_and_chorus():
    lyrics = (
        "[Verse]\n" + "가" * 30 + "\n짧아\n정상적인 길이의 행이에요\n"
        "[Chorus]\n다섯 음절 행\n또 다섯 음절\n"
        "[Chorus]\n아주 긴 후렴 행으로 음절 수가 훨씬 많아요\n짧\n"
    )
    a = sb.analyze_lyrics(lyrics)
    codes = {w["code"] for w in a["warnings"]}
    ok = ("VERY_LONG_LINE" in codes and "SHORT_LINE" in codes
          and a["summary"]["chorus"]["consistent"] is False
          and "CHORUS_INCONSISTENT" in codes)
    # 일관된 후렴은 통과 판정이어야 한다
    good = sb.analyze_lyrics(SAMPLE)
    ok = ok and good["summary"]["chorus"]["consistent"] is True
    return ok, f"감지 코드={sorted(codes)}, 샘플 후렴 일관성={good['summary']['chorus']['consistent']}"


def v03_structure_tags():
    lyrics = "[Verse 1]\n가사 한 줄\n[Final Chorus]\n후렴 한 줄\n[Bridge]\n다리 한 줄\n[WeirdTag]\n이상한 구간\n"
    a = sb.analyze_lyrics(lyrics)
    bases = [s["tag_base"] for s in a["sections"]]
    codes = {w["code"] for w in a["warnings"]}
    ok = bases == ["verse", "chorus", "bridge", "weirdtag"] and "UNKNOWN_TAG" in codes
    ok = ok and sb.normalize_tag("Pre Chorus") == "pre-chorus" and sb.normalize_tag("Chorus (x2)") == "chorus"
    return ok, f"정규화 결과={bases}, UNKNOWN_TAG 감지={'UNKNOWN_TAG' in codes}"


def v04_empty_lyrics():
    results = []
    for text in ("", "   \n\n  ", "[Verse]\n[Chorus]\n"):
        try:
            sb.analyze_lyrics(text)
            results.append(False)
        except sb.SketchError:
            results.append(True)
        except Exception:
            results.append(False)
    return all(results), f"빈 가사 3종 모두 SketchError로 우아하게 거부: {results}"


def v05_mixed_english():
    syls = sb.split_line_syllables("오늘도 shine 해요 melody")
    texts = [s["text"] for s in syls]
    scores = sb.estimate_stress(syls)
    ok = (len(syls) == 9 and len(scores) == 9 and len(sb.stress_pattern(scores)) == 9
          and "shine" in texts and all(0 <= s <= 1 for s in scores))
    # 강세: 어절 첫 음절이 비첫 음절보다 높거나 같아야 함
    ok = ok and scores[0] >= scores[1]
    return ok, f"음절={texts}, 강세={scores}"


def v06_html_editor():
    sketch = sb.build_sketch(sb.analyze_lyrics(SAMPLE), title="test")
    html = sb.build_editor_html(sketch)
    required = [
        "cdn.jsdelivr.net/npm/tone@", 'id="grid"', 'id="playBtn"', 'id="energyCanvas"',
        'id="exportBtn"', 'id="importFile"', 'id="jsonBox"', "Tone.Synth", "mousedown",
        "energyControls", "importSketch",
    ]
    missing = [r for r in required if r not in html]
    m = re.search(r"let sketch = (\{.*?\});\nconst PITCHES", html, re.S)
    embedded_ok = False
    if m:
        embedded = json.loads(m.group(1))
        embedded_ok = len(sb.flatten_notes(embedded)) == len(sb.flatten_notes(sketch))
    ok = not missing and embedded_ok and html.strip().endswith("</html>")
    return ok, f"누락 요소={missing or '없음'}, 임베드 JSON 음절 수 일치={embedded_ok}, HTML {len(html)}자"


def v07_midi_validity():
    sketch = sb.build_sketch(sb.analyze_lyrics(SAMPLE), title="test", tempo_bpm=112)
    # 쉼표 2개 삽입
    flat = sb.flatten_notes(sketch)
    flat[3][3]["rest"] = True
    flat[10][3]["rest"] = True
    expected_notes = sum(1 for *_, s, _sec in [(a, b, c, d, e) for a, b, c, d, e in flat] if not s["rest"])
    expected_lyrics = [s["text"] for _, _, _, s, _ in flat if not s["rest"]]
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "guide.mid"
        info = sb.write_midi_own(sketch, path)
        raw = path.read_bytes()
        summary = sb.parse_midi_summary(path)
    ok = (raw[:4] == b"MThd" and summary["format"] == 1 and summary["tracks"] == 2
          and summary["division"] == 480 and summary["notes"] == expected_notes
          and summary["lyrics"] == expected_lyrics
          and abs(summary["tempo_bpm"] - 112) < 0.2 and info["bytes"] == len(raw))
    return ok, (f"{info['bytes']} bytes, 노트 {summary['notes']}/{expected_notes}, "
                f"트랙 {summary['tracks']}, 템포 {summary['tempo_bpm']} BPM, 가사 메타 {len(summary['lyrics'])}개")


def v08_json_roundtrip():
    sketch = sb.build_sketch(sb.analyze_lyrics(SAMPLE), title="왕복", tempo_bpm=96)
    sketch["sections"][3]["energy"] = 0.93
    sb.flatten_notes(sketch)[5][3]["midi"] = 72
    back = sb.load_sketch_json(sb.sketch_to_json(sketch))
    def sig(sk):
        return ([(s["text"], s["midi"], s["rest"], s["duration_beats"]) for _, _, _, s, _ in sb.flatten_notes(sk)],
                [sec["energy"] for sec in sk["sections"]], sk["tempo_bpm"], sk["title"])
    ok = sig(sketch) == sig(back)
    return ok, f"음절 {len(sb.flatten_notes(sketch))}개 왕복 동일={ok}"


def v09_energy_tags():
    high = sb.build_sketch(sb.analyze_lyrics(SAMPLE), tempo_bpm=128)
    for sec in high["sections"]:
        sec["energy"] = 0.95 if sec["tag_base"] in ("chorus", "hook") else 0.25
    # 넓은 음역 강제: 음절마다 옥타브 점프
    for i, (_, _, _, s, _) in enumerate(sb.flatten_notes(high)):
        s["midi"] = 60 if i % 2 == 0 else 79
    low = sb.build_sketch(sb.analyze_lyrics(SAMPLE), tempo_bpm=72)
    for sec in low["sections"]:
        sec["energy"] = 0.2
    for _, _, _, s, _ in sb.flatten_notes(low):
        s["midi"] = 64
    th, tl = sb.suggest_suno_tags(high), sb.suggest_suno_tags(low)
    ok = ("high energy" in th["style_string"] and "dynamic build-up" in th["style_string"]
          and "wide vocal range" in th["style_string"] and "soft" in tl["style_string"]
          and th["style_string"] != tl["style_string"]
          and any("sing-along chorus" in m for m in th["section_metatags"])
          and th["stats"]["energy_range"] > tl["stats"]["energy_range"])
    return ok, f"고에너지=[{th['style_string']}] / 저에너지=[{tl['style_string']}]"


def v10_broken_input():
    checks = []
    try:
        sb.load_sketch_json("{이건 깨진 json")
        checks.append(False)
    except sb.SketchError:
        checks.append(True)
    try:
        sb.validate_sketch({"sections": "배열아님"})
        checks.append(False)
    except sb.SketchError:
        checks.append(True)
    # 범위 밖 음높이는 클램프
    sk = sb.build_sketch(sb.analyze_lyrics("[Verse]\n가나다라\n"))
    sb.flatten_notes(sk)[0][3]["midi"] = 999
    fixed = sb.validate_sketch(json.loads(sb.sketch_to_json(sk)))
    checks.append(sb.flatten_notes(fixed)[0][3]["midi"] == 127 and fixed["_clamped_notes"] == 1)
    # CLI: 없는 파일 / 깨진 JSON -> 종료코드 2, 트레이스백 없음
    with tempfile.TemporaryDirectory() as td:
        broken = Path(td) / "broken.json"
        broken.write_text("{nope", encoding="utf-8")
        for argv in ([sys.executable, str(HERE / "sketchboard.py"), "analyze", str(Path(td) / "없음.txt")],
                     [sys.executable, str(HERE / "sketchboard.py"), "export", str(broken), "--midi", str(Path(td) / "x.mid")]):
            r = subprocess.run(argv, capture_output=True, text=True)
            checks.append(r.returncode == 2 and "Traceback" not in r.stderr and "오류" in r.stderr)
    return all(checks), f"깨진 입력 처리 5종: {checks}"


VARIABLES = [
    ("V01 음절 수 정확성 (알려진 가사 대조)", v01_syllable_accuracy),
    ("V02 행 길이 경고 + 후렴 일관성 탐지", v02_line_length_and_chorus),
    ("V03 구조 태그 인식·정규화", v03_structure_tags),
    ("V04 빈 가사 처리", v04_empty_lyrics),
    ("V05 영어 혼합 가사 처리", v05_mixed_english),
    ("V06 HTML 에디터 생성·필수 요소", v06_html_editor),
    ("V07 MIDI 파일 유효성 (헤더·트랙 파싱)", v07_midi_validity),
    ("V08 윤곽 JSON 왕복 변환", v08_json_roundtrip),
    ("V09 에너지 곡선 반영 태그 생성", v09_energy_tags),
    ("V10 깨진 입력 처리", v10_broken_input),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    args = ap.parse_args()
    print(f"=== 복합 검사 {args.round}차 (변수 10종 동시 검사) ===")
    all_ok = True
    for name, fn in VARIABLES:
        try:
            ok, detail = fn()
        except Exception as e:  # 검사 자체 예외도 실패로 기록
            ok, detail = False, f"예외 발생: {type(e).__name__}: {e}"
        print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")
        all_ok = all_ok and ok
    print(f"=== {args.round}차 결과: {'전 변수 통과 ✅' if all_ok else '실패 변수 있음 — 강화 후 전체 재검사 필요 ❌'} ===")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
