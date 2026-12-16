#!/usr/bin/env python3
"""test_composite.py — Suno Optimizer 강화 검수 복합 테스트 (루안 강화 프로토콜).

변수 10종을 하나의 복합 실행으로 검사한다. 전부 통과해야 PASS이며,
하나라도 실패하면 강화 후 전체 재검사하고 통과 차수를 기록한다.

변수:
  V1  버전별 글자 수 제한 (v4 Style 200·Lyrics 3000 / v5.5 Style 1000, 초과 검출)
  V2  태그 충돌 없음 (모순 쌓기 방지: checker 충돌 + 확장 모순, 적대적 입력 해소)
  V3  구조 태그 완결성 (표준 8단 순서, 코러스 전문 반복, 파이프 큐·[End], 자기 줄 배치)
  V4  보컬 태그 일관성 (단일 보컬 지시, 바이블 성별 매핑, 인스트루멘털 처리, 누락 검출)
  V5  금지 아티스트명 없음 (가사·스타일·모방 패턴 정화)
  V6  바이블 연동 정확성 (장르·모티프·음색·BPM·금지 요소, 없는 캐릭터 거부)
  V7  언어 태그 (sung in Korean 첫 태그, 원문 스크립트, 발음 교정, 누락 경고)
  V8  효과 태그 유효성 (사전 내 태그, 소리 묘사 프로덕션, 디스크립터 4~7, 순서, Exclude 규칙)
  V9  깨진 입력 (없는 파일·깨진 JSON·타입 오류·알 수 없는 값 → 종료 2, 트레이스백 없음)
  V10 checker 통과 + 버전 프로파일 (v4/v4.5/v5/v5.5/v6 빌드 전부 PASS, 토너먼트 연동, K-Pop)
  V-C 복합 메가 케이스 (바이블+v6+적대적 extra 동시 투입)

사용법: python3 test_composite.py [--verbose]
종료 코드: 0=전부 통과, 1=실패 있음
"""
import argparse
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OPT_PATH = HERE / "suno_optimizer.py"
TOURNAMENT_PATH = HERE.parent / "prompt-tournament" / "tournament.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


OPT = _load("suno_optimizer", OPT_PATH)
BIBLES = OPT.load_bibles()

results = []


def record(var_id, var_name, checks):
    passed = all(c[1] for c in checks)
    detail = "; ".join(f"{'OK' if c[1] else 'NG'} {c[0]}" + (f" [{c[2]}]" if len(c) > 2 and c[2] and not c[1] else "")
                       for c in checks)
    results.append((var_id, var_name, passed, detail))
    return passed


def build(data):
    return OPT.build_song(OPT.parse_input(data), BIBLES)


def check_of(result, strict=False):
    issues, stats, _notes = OPT.run_check(
        result["style_prompt"], result["lyrics_skeleton"],
        result["exclude_styles"], result["version"], strict=strict,
        descriptor_style=result.get("descriptor_style"))
    return issues, stats


def codes(issues):
    return [c for _l, c, _m in issues]


def errors(issues):
    return [(c, m) for l, c, m in issues if l == "ERROR"]


def run_cli(*args, stdin_data=None):
    p = subprocess.run([sys.executable, str(OPT_PATH), *args],
                       capture_output=True, text=True, input=stdin_data,
                       stdin=subprocess.DEVNULL if stdin_data is None else None)
    return p.returncode, p.stdout, p.stderr


def normalized_tags(lyrics):
    normalized, _ = OPT.normalize_lyrics_for_checker(lyrics)
    sections = OPT.CHECKER.parse_sections(normalized)
    return [f"[{s[0]}]" for s in sections if s[0]]


# ---------------------------------------------------------------- V1
def test_v1():
    v4 = build({"topic": "아주 긴 주제 " * 12, "genre": "pop", "version": "v4",
                "extra_tags": ["bright synth", "catchy hook", "dance beat", "sparkling piano",
                               "extra long production description tag here", "another extra tag"]})
    v55 = build({"topic": "별빛 항해", "character": "루안", "version": "v5.5"})
    # 외부 과길이 스타일 검출
    long_style = "pop, " + "x" * 300
    issues = OPT.lint_song(long_style, v55["lyrics_skeleton"], [], "v4")
    record("V1", "버전별 글자 수 제한", [
        ("v4 스타일 200자 이하", len(v4["style_prompt"]) <= 200, f"len={len(v4['style_prompt'])}"),
        ("v4 가사 3000자 이하", len(v4["lyrics_skeleton"]) <= 3000, f"len={len(v4['lyrics_skeleton'])}"),
        ("v4 제목 80자 이하", len(v4["title"]) <= 80, f"len={len(v4['title'])}"),
        ("v5.5 스타일 1000자 이하·800자 소프트 이내",
         len(v55["style_prompt"]) <= 800, f"len={len(v55['style_prompt'])}"),
        ("v4 과길이 스타일 STYLE_OVER_LIMIT 검출", "STYLE_OVER_LIMIT" in codes(issues), str(codes(issues))),
    ])


# ---------------------------------------------------------------- V2
def test_v2():
    adversarial = [
        {"topic": "모순 테스트", "genre": "ballad", "mood": "energetic",
         "extra_tags": ["fast tempo", "high energy"]},
        {"topic": "모순 테스트", "genre": "folk", "extra_tags": ["edm", "synthwave heavy"]},
        {"topic": "모순 테스트", "vocal": "female", "extra_tags": ["male vocal"]},
        {"topic": "모순 테스트", "vocal": "instrumental", "extra_tags": ["female vocal", "singing"]},
        {"topic": "모순 테스트", "mood": "calm", "extra_tags": ["aggressive", "heavy metal"]},
    ]
    checks = []
    for i, data in enumerate(adversarial, 1):
        r = build(data)
        issues, _ = check_of(r)
        bad = [c for c in codes(issues) if c in ("STYLE_CONFLICT", "CONTRADICTION")]
        checks.append((f"적대적 입력 {i} 충돌 0건", not bad, f"{bad} style={r['style_prompt']}"))
    # 외부 모순 스타일 검출 (양성 대조: 린터가 실제로 잡는지)
    bad_issues = OPT.lint_song("calm, aggressive, lo-fi, heavy metal, female vocal",
                               build({"topic": "대조"})["lyrics_skeleton"], [], "v5.5")
    checks.append(("외부 모순 스타일 CONTRADICTION 검출", "CONTRADICTION" in codes(bad_issues),
                   str(codes(bad_issues))))
    record("V2", "태그 충돌 없음 (모순 쌓기 방지)", checks)


# ---------------------------------------------------------------- V3
def test_v3():
    std = build({"topic": "별빛 항해", "version": "v5"})
    tags = normalized_tags(std["lyrics_skeleton"])
    v6 = build({"topic": "별빛 항해", "version": "v6"})
    # 코러스 본문 동일성 (전문 반복)
    normalized, _ = OPT.normalize_lyrics_for_checker(std["lyrics_skeleton"])
    sections = OPT.CHECKER.parse_sections(normalized)
    chorus_bodies = [re.sub(r"\s+", " ", s[2].strip()) for s in sections if s[1] == "chorus"]
    # 태그 자기 줄 배치
    own_line = all(re.match(r"^\[[^\]]+\]$", ln.strip()) or not ln.strip().startswith("[")
                   for ln in std["lyrics_skeleton"].splitlines())
    record("V3", "구조 태그 완결성", [
        ("표준 구조 8단 순서 정확", tags == OPT.STRUCTURE_STANDARD, f"{tags}"),
        ("코러스 2회 전문 동일 반복", len(chorus_bodies) == 2 and len(set(chorus_bodies)) == 1,
         f"n={len(chorus_bodies)} uniq={len(set(chorus_bodies))}"),
        ("[Chorus x2] 약어 없음", not re.search(r"x\s*\d+\]", std["lyrics_skeleton"]), ""),
        ("구조 태그 자기 줄 배치", own_line, ""),
        ("v6 파이프 큐 포함", "[Chorus | full voice, hook up front]" in v6["lyrics_skeleton"], ""),
        ("v6 [End | clean ending] 포함", "[End | clean ending]" in v6["lyrics_skeleton"], ""),
        ("v5는 파이프 큐·[End] 없음", "|" not in std["lyrics_skeleton"] and "[End" not in std["lyrics_skeleton"], ""),
    ])


# ---------------------------------------------------------------- V4
def test_v4():
    female = build({"topic": "테스트", "vocal": "female"})
    male = build({"topic": "테스트", "vocal": "male"})
    duet = build({"topic": "테스트", "vocal": "duet"})
    inst = build({"topic": "테스트", "vocal": "instrumental", "genre": "ambient"})
    luan = build({"topic": "테스트", "character": "루안"})   # tenor -> male
    luca = build({"topic": "테스트", "character": "루카"})   # soprano -> female
    missing = OPT.lint_song("k-pop, upbeat, bright synth, 126 BPM",
                            female["lyrics_skeleton"], [], "v5.5")
    inst_issues, _ = check_of(inst)
    record("V4", "보컬 태그 일관성", [
        ("female: female vocal 포함·male vocal 없음",
         "female vocal" in female["style_prompt"]
         and not re.search(r"(?<![A-Za-z])male vocal(?![A-Za-z])", female["style_prompt"]),
         female["style_prompt"]),
        ("male: male vocal 포함·female vocal 없음",
         re.search(r"(?<![A-Za-z])male vocal(?![A-Za-z])", male["style_prompt"])
         and "female vocal" not in male["style_prompt"],
         male["style_prompt"]),
        ("duet: 단일 듀엣 디스크립터", "duet vocals" in duet["style_prompt"], duet["style_prompt"]),
        ("루안(테너 바이블) -> male", "male vocal" in luan["style_prompt"], luan["style_prompt"]),
        ("루카(소프라노 바이블) -> female", "female vocal" in luca["style_prompt"], luca["style_prompt"]),
        ("instrumental: 스타일 instrumental + Exclude vocals 차단",
         "instrumental" in inst["style_prompt"] and "vocals" in inst["exclude_styles"],
         f"{inst['style_prompt']} / {inst['exclude_styles']}"),
        ("instrumental 검수 ERROR 0", not errors(inst_issues), str(errors(inst_issues))),
        ("보컬 지시 누락 VOCAL_MISSING 검출", "VOCAL_MISSING" in codes(missing), str(codes(missing))),
    ])


# ---------------------------------------------------------------- V5
def test_v5():
    r = build({"topic": "BTS처럼 빛나는 Taylor Swift 스타일 무대",
               "extra_tags": ["in the style of Ed Sheeran", "아이유 감성"]})
    issues, _ = check_of(r)
    haystack = r["style_prompt"] + "\n" + r["lyrics_skeleton"] + "\n" + r["title"]
    leaked = [name for name in ("BTS", "Taylor Swift", "Ed Sheeran", "아이유")
              if OPT._artist_patterns(name).search(haystack)]
    record("V5", "금지 아티스트명 없음", [
        ("아티스트명 잔존 0건", not leaked, f"leaked={leaked}"),
        ("checker ARTIST 계열 ERROR 0",
         not [c for c in codes(issues) if c.startswith("ARTIST")], str(codes(issues))),
        ("정화 경고 기록", len(r["warnings"]) >= 2, f"warnings={r['warnings']}"),
        ("주제 대체 후에도 빌드 성공", bool(r["style_prompt"]) and bool(r["lyrics_skeleton"]), ""),
    ])


# ---------------------------------------------------------------- V6
def test_v6():
    luan = build({"topic": "별빛 항해", "character": "루안"})
    teo = build({"topic": "별지도", "character": "테오", "extra_tags": ["muddy mix"]})
    checks = [
        ("루안 장르 heroic orchestral 연동", "heroic orchestral" in luan["style_prompt"], luan["style_prompt"]),
        ("루안 모티프 brass & choir 연동", "brass & choir" in luan["style_prompt"], luan["style_prompt"]),
        ("루안 음색 bright powerful 연동", "bright powerful" in luan["style_prompt"], luan["style_prompt"]),
        ("루안 BPM 114~139 범위", 114 <= luan["meta"]["bpm"] <= 139, f"bpm={luan['meta']['bpm']}"),
        ("루안 금지 off-key vocals -> Exclude", "off-key vocals" in luan["exclude_styles"],
         str(luan["exclude_styles"])),
        ("테오 BPM 59~79 범위", 59 <= teo["meta"]["bpm"] <= 79, f"bpm={teo['meta']['bpm']}"),
        ("테오 금지 muddy mix는 Style에 없음·Exclude에 있음",
         "muddy mix" not in teo["style_prompt"] and "muddy mix" in teo["exclude_styles"],
         f"{teo['style_prompt']} / {teo['exclude_styles']}"),
    ]
    try:
        build({"topic": "테스트", "character": "없는캐릭터"})
        checks.append(("없는 캐릭터 거부", False, "예외 없음"))
    except OPT.InputError:
        checks.append(("없는 캐릭터 거부", True, ""))
    record("V6", "바이블 연동 정확성", checks)


# ---------------------------------------------------------------- V7
def test_v7():
    ko = build({"topic": "사랑해 별빛", "language": "한국어",
                "pronunciation_fixes": {"사랑해": "Sa-rang-hae"}})
    en = build({"topic": "starlight voyage", "language": "en"})
    ja = build({"topic": "星の旅", "language": "일본어"})
    hangul_ko = sum(1 for ch in ko["lyrics_skeleton"] if "가" <= ch <= "힣")
    kana_ja = sum(1 for ch in ja["lyrics_skeleton"] if "ぁ" <= ch <= "ヶ")
    missing = OPT.lint_song("k-pop, female vocal, upbeat", ko["lyrics_skeleton"], [], "v5.5")
    record("V7", "언어 태그", [
        ("ko 첫 태그 'sung in Korean'", ko["descriptors"][0] == "sung in Korean", str(ko["descriptors"])),
        ("ko 가사 한글 원문", hangul_ko > 50, f"hangul={hangul_ko}"),
        ("발음 교정 적용 (사랑해 -> Sa-rang-hae)", "Sa-rang-hae" in ko["lyrics_skeleton"], ""),
        ("en 언어 태그 없음·영어 가사", "sung in" not in en["style_prompt"]
         and "we fly together" in en["lyrics_skeleton"], en["style_prompt"]),
        ("ja 첫 태그 'sung in Japanese'·가나 가사",
         ja["descriptors"][0] == "sung in Japanese" and kana_ja > 20,
         f"{ja['descriptors']} kana={kana_ja}"),
        ("언어 태그 누락 LANG_TAG_MISSING 검출", "LANG_TAG_MISSING" in codes(missing), str(codes(missing))),
    ])


# ---------------------------------------------------------------- V8
def test_v8():
    r = build({"topic": "별빛 항해", "character": "루안"})
    all_effects = set()
    for tags in OPT.EFFECT_TAGS_BY_GENRE.values():
        all_effects.update(tags)
    for tags in OPT.EFFECT_TAGS_BY_MOOD.values():
        all_effects.update(tags)
    desc = r["descriptors"]
    # 순서: 언어 -> genre -> mood -> instrument -> vocal -> production -> BPM
    order_ok = (desc[0] == "sung in Korean" and desc[1] == r["meta"]["genre"]
                and desc[2] == r["meta"]["mood"] and desc[3] == r["meta"]["instrument"]
                and "vocal" in desc[4] and desc[5] == r["meta"]["production"]
                and desc[6].endswith("BPM"))
    quality = build({"topic": "테스트", "extra_tags": ["professional mastered high quality", "no drums"]})
    record("V8", "효과 태그 유효성", [
        ("효과 태그 전부 사전 내", set(r["effect_tags"]) <= all_effects, str(r["effect_tags"])),
        ("디스크립터 4~7개", 4 <= len(desc) <= 7, f"n={len(desc)}"),
        ("태그 순서 Genre→Mood→Instruments→Vocals→Production→BPM", order_ok, str(desc)),
        ("프로덕션 소리 묘사 (사전 내)", r["meta"]["production"] in OPT.PRODUCTION_PHRASES
         or r["meta"]["production"] in [v[4] for v in OPT.GENRE_TABLE.values()],
         r["meta"]["production"]),
        ("품질 판정어 제거·교체", not any(b in quality["style_prompt"].lower()
                                          for b in OPT.BANNED_QUALITY_WORDS), quality["style_prompt"]),
        ("'no drums' Style에서 Exclude로 이동",
         "no drums" not in quality["style_prompt"].lower() and "drums" in quality["exclude_styles"],
         f"{quality['style_prompt']} / {quality['exclude_styles']}"),
        ("Exclude 1~5개 평문", 1 <= len(r["exclude_styles"]) <= 5
         and not any(re.match(r"^(no|without)\s+", t) for t in r["exclude_styles"]),
         str(r["exclude_styles"])),
        ("Style에 대괄호 구조 태그 없음", "[" not in r["style_prompt"], r["style_prompt"]),
    ])


# ---------------------------------------------------------------- V9
def test_v9(tmp):
    bad_json = Path(tmp) / "bad.json"
    bad_json.write_text("{깨진 json", encoding="utf-8")
    cases = [
        ("없는 입력 파일", ["build", str(Path(tmp) / "nope.json")]),
        ("깨진 JSON", ["build", str(bad_json)]),
        ("주제·캐릭터 모두 없음", ["build", "--genre", "pop"]),
        ("알 수 없는 버전", ["build", "--topic", "x", "--version", "v9"]),
        ("알 수 없는 보컬", ["build", "--topic", "x", "--vocal", "외계인"]),
        ("BPM 범위 초과", ["build", "--topic", "x", "--bpm", "999"]),
        ("없는 캐릭터", ["build", "--topic", "x", "--character", "없는캐릭터"]),
        ("없는 빌드 파일 검수", ["check", str(Path(tmp) / "nope.json")]),
        ("변형 수 범위 초과", ["variants", "--topic", "x", "-n", "99"]),
        ("입력 없음", ["build"]),
    ]
    checks = []
    for name, argv in cases:
        rc, _out, err = run_cli(*argv)
        checks.append((f"{name}: 종료 2·트레이스백 없음",
                       rc == 2 and "Traceback" not in err, f"rc={rc} err={err.strip()[:80]}"))
    # 타입 오류 (JSON 경유)
    typed = Path(tmp) / "typed.json"
    typed.write_text(json.dumps({"topic": "x", "genre": 123}), encoding="utf-8")
    rc, _o, err = run_cli("build", str(typed))
    checks.append(("타입 오류 genre=123: 종료 2", rc == 2 and "Traceback" not in err, f"rc={rc}"))
    typed2 = Path(tmp) / "typed2.json"
    typed2.write_text(json.dumps({"topic": "x", "pronunciation_fixes": ["사랑해"]}), encoding="utf-8")
    rc, _o, err = run_cli("build", str(typed2))
    checks.append(("타입 오류 pronunciation_fixes: 종료 2", rc == 2 and "Traceback" not in err, f"rc={rc}"))
    # 양성 대조
    rc, _o, _e = run_cli("build", "--topic", "별빛", "--json")
    checks.append(("정상 입력 종료 0 (양성 대조)", rc == 0, f"rc={rc}"))
    record("V9", "깨진 입력 처리", checks)


# ---------------------------------------------------------------- V10
def test_v10(tmp):
    checks = []
    matrix = [
        ("v4", {"topic": "별빛 항해", "character": "루안", "version": "v4"}),
        ("v4.5", {"topic": "별빛 항해", "character": "루안", "version": "v4.5"}),
        ("v5", {"topic": "starlight voyage", "language": "en", "genre": "pop", "version": "v5"}),
        ("v5.5", {"topic": "별빛 항해", "character": "루안", "version": "v5.5"}),
        ("v6", {"topic": "별빛 항해", "character": "루안", "version": "v6"}),
        ("kpop-switchup", {"topic": "별빛 무대", "genre": "k-pop", "kpop_switchup": True,
                           "code_switching": True, "version": "v5.5"}),
        ("instrumental", {"topic": "달빛 서재", "genre": "ambient", "vocal": "instrumental"}),
        ("ballad-male", {"topic": "이별의 밤", "genre": "발라드", "vocal": "남성"}),
        ("duet-ja", {"topic": "星の旅", "language": "ja", "vocal": "duet", "genre": "j-pop"}),
    ]
    built = {}
    for name, data in matrix:
        r = build(data)
        built[name] = r
        issues, _ = check_of(r)
        checks.append((f"{name} build->check PASS (ERROR 0)", not errors(issues),
                       str(errors(issues))))
    checks.append(("v4.5 대화형 서술문 형식",
                   built["v4.5"]["style_prompt"].startswith("Sung in Korean. A ")
                   and "track at" in built["v4.5"]["style_prompt"], built["v4.5"]["style_prompt"][:80]))
    v6style = built["v6"]["style_prompt"].lower()
    checks.append(("v6 브리프: 에너지 변화 서술", "verse" in v6style and "chorus" in v6style, ""))
    checks.append(("v6 브리프: 보컬 배치 서술", "above the band" in v6style, ""))
    checks.append(("v6 브리프: 끝맺음 서술", "final stop" in v6style, ""))
    kpop_tags = normalized_tags(built["kpop-switchup"]["lyrics_skeleton"])
    checks.append(("K-Pop 스위치업 구조 (Post-Chorus·랩 벌스·댄스 브레이크)",
                   "[Post-Chorus]" in kpop_tags and "[Verse 3]" in kpop_tags
                   and "[Instrumental]" in kpop_tags, str(kpop_tags)))
    checks.append(("K-Pop 코드스위칭 영어 훅",
                   "Shine on, we run to the light" in built["kpop-switchup"]["lyrics_skeleton"], ""))

    # 토너먼트 연동: variants 생성 -> tournament page 호환
    inp = OPT.parse_input({"topic": "별빛 항해", "character": "루안"})
    data = OPT.generate_variants(inp, BIBLES, 12, 42)
    labels = [v["label"] for v in data["variants"]]
    desc_ok = all(4 <= len(OPT.split_descriptors(v["style_prompt"])) <= 7 for v in data["variants"])
    lang_first = all(v["style_prompt"].startswith("sung in Korean") for v in data["variants"])
    tournament = _load("prompt_tournament", TOURNAMENT_PATH)
    vpath = Path(tmp) / "variants.json"
    OPT.write_json_file(vpath, data)
    try:
        loaded = tournament.load_variants(str(vpath))
        page = tournament.render_vote_page(loaded, tournament.build_schedule(labels, 3, 42), 4)
        page_ok = "후보 A" in page
    except Exception as e:  # noqa: BLE001
        page_ok = False
        page = str(e)
    checks.append(("variants 12개·라벨 유일", len(data["variants"]) == 12 and len(set(labels)) == 12,
                   str(labels)))
    checks.append(("variants checker 전수 통과", all(v["checker_pass"] for v in data["variants"]),
                   data["optimizer"]["checker_pass"]))
    checks.append(("variants 디스크립터 4~7·언어 첫 태그", desc_ok and lang_first, ""))
    checks.append(("tournament page 호환", page_ok, str(page)[:80]))
    checks.append(("바이블 고정 요소 (악기·보컬 fixed)", data["base_json"]["fixed"] == ["instrument", "vocal"],
                   str(data["base_json"]["fixed"])))
    record("V10", "checker 통과 + 버전 프로파일 + 토너먼트 연동", checks)


# ---------------------------------------------------------------- V-C 메가
def test_mega():
    r = build({
        "topic": "BTS처럼 빛나는 루안의 별빛 항해 대모험",
        "character": "루안", "version": "v6", "mood": "calm",
        "extra_tags": ["aggressive heavy metal", "professional mastered", "no drums",
                       "in the style of Taylor Swift", "female vocal"],
        "pronunciation_fixes": {"항해": "Hang-hae"},
    })
    issues, _ = check_of(r)
    haystack = (r["style_prompt"] + r["lyrics_skeleton"] + r["title"]).lower()
    record("V-C", "복합 메가 케이스 (바이블+v6+적대적 extra 동시)", [
        ("검수 ERROR 0", not errors(issues), str(errors(issues))),
        ("아티스트명 잔존 0", "bts" not in haystack and "taylor" not in haystack, ""),
        ("품질 판정어 잔존 0", not any(b in haystack for b in OPT.BANNED_QUALITY_WORDS), ""),
        ("모순 해소 (calm+aggressive 동시 없음)",
         not ("calm" in r["style_prompt"].lower() and "aggressive" in r["style_prompt"].lower()),
         r["style_prompt"][:120]),
        ("보컬 일관성 (루안 male 유지)", "male vocal" in r["style_prompt"].lower()
         and "female vocal" not in r["style_prompt"].lower(), r["style_prompt"][:160]),
        ("'no drums' Exclude 이동", "drums" in r["exclude_styles"], str(r["exclude_styles"])),
        ("v6 파이프 큐·[End] 유지", "[End | clean ending]" in r["lyrics_skeleton"], ""),
        ("바이블 BPM 범위 유지", 114 <= r["meta"]["bpm"] <= 139, f"bpm={r['meta']['bpm']}"),
    ])


# ---------------------------------------------------------------- V11 Exclude 없는 모드
def test_v11():
    data = {
        "topic": "별빛 항해", "character": "루안", "version": "v5.5",
        "avoid": ["trap hi-hats", "edm drops", "autotune"],
    }
    r = OPT.build_song(OPT.parse_input(data), BIBLES, no_exclude=True)
    issues, _ = check_of(r)
    style = r["style_prompt"].lower()
    subs = {s["excluded"]: s["positive"] for s in r["positive_substitutions"]}
    record("V11", "Exclude 없는 모드 (긍정 치환)", [
        ("Exclude 비어 있음", r["exclude_styles"] == [] and r["suno_fields"]["exclude_styles"] == "",
         str(r["exclude_styles"])),
        ("no_exclude_mode 플래그", r["no_exclude_mode"] is True, ""),
        ("성별 잠금 치환 (female vocals → male 강화)",
         any("male" in t for t in subs.get("female vocals", [])), str(subs)),
        ("trap hi-hats 치환", subs.get("trap hi-hats") == ["live acoustic drums"], str(subs)),
        ("edm drops 치환", subs.get("edm drops") == ["orchestral arrangement"], str(subs)),
        ("autotune 치환", subs.get("autotune") == ["natural unprocessed vocal"], str(subs)),
        ("Style에 부정 표현 없음", not any(w in style for w in ("no ", "without", "not ")), style[:160]),
        ("Style에 제외 대상 단어 잔존 없음",
         not any(w in style for w in ("trap", "edm", "autotune", "female")), style[:160]),
        ("검수 ERROR 0", not errors(issues), str(errors(issues))),
        ("디스크립터 상한 유지", len(r["descriptors"]) <= 7, str(r["descriptors"])),
        ("BPM 슬롯 유지 (치환에 밀리지 않음)",
         any(d.endswith("BPM") for d in r["descriptors"]), str(r["descriptors"])),
        ("off-key vocals → pitch-perfect 반영 (instrumental 오치환 아님)",
         "pitch-perfect" in style and "instrumental" not in style, style[:200]),
        ("trap hi-hats 치환이 Style에 실제 반영", "live acoustic drums" in style, style[:200]),
        ("autotune 치환이 Style에 실제 반영", "natural unprocessed" in style, style[:200]),
        ("남성 보컬 중복 디스크립터 없음",
         style.count("male vocal") == 1, style[:200]),
    ])


def main():
    ap = argparse.ArgumentParser(description="Suno Optimizer 강화 검수 복합 테스트")
    ap.add_argument("--verbose", action="store_true", help="실패 상세 출력")
    ap.add_argument("--round", type=int, default=None, help="검사 차수 표기")
    args = ap.parse_args()

    test_v1()
    test_v2()
    test_v3()
    test_v4()
    test_v5()
    test_v6()
    test_v7()
    test_v8()
    with tempfile.TemporaryDirectory(prefix="suno_opt_") as tmp:
        test_v9(tmp)
        test_v10(tmp)
    test_mega()
    test_v11()

    print("=" * 72)
    print("Suno Optimizer 강화 검수 — 복합 테스트 결과" + (f" ({args.round}차 검사)" if args.round else ""))
    print("=" * 72)
    for var_id, var_name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {var_id} {var_name}")
        if args.verbose or not passed:
            print(f"       {detail}")
    passed_n = sum(1 for r in results if r[2])
    print("-" * 72)
    print(f"변수 통과: {passed_n}/{len(results)} (V1~V11 + 복합 메가 V-C)")
    all_pass = passed_n == len(results)
    print(f"최종 판정: {'PASS — 강화 검수 프로토콜 통과' if all_pass else 'FAIL — 강화 후 전체 재검사 필요'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
