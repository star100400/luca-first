#!/usr/bin/env python3
"""test_composite.py — 루루 크루 음악·콘텐츠부 강화 검수 복합 테스트 세트.

강화 검수 프로토콜(비전검사기 방식) 소급 적용용 재검사 스크립트다.
프로그램별로 테스트 변수 10가지를 정하고, 하나의 복합 실행으로 전부
걸러내는지 검사한다. 정상 케이스를 섞어 오탐도 함께 확인한다.
10가지 전부 정확히 잡아내야 통과이며, 하나라도 놓치거나 오탐하면 FAIL이다.

사용법:
  python3 test_composite.py            # 전체 실행 (종료 코드 0=전부 통과, 1=실패 있음)
  python3 test_composite.py --verbose  # 실패 상세까지 출력

안전장치:
  - music_archive 테스트는 임시 DB(tempfile)만 사용한다. 실제 DB(music_archive.db)는
    해시를 전후 비교해 오염이 없음을 함께 검증한다.
  - suno_checker 테스트 가사는 임시 폴더에 쓴다.
"""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUNO = HERE / "suno_checker.py"
ARCHIVE = HERE / "music_archive.py"
REAL_DB = HERE / "music_archive.db"
GOOD_LYRICS = HERE / "samples" / "good_lyrics.txt"

GOOD_STYLE = "k-pop, female vocal, upbeat, bright synth, adventure"

# 정상 구조 가사 (Intro/Verse/Chorus×2/Bridge/Outro, 후렴 동일 반복)
BASE_LYRICS = """[Intro]
별빛이 쏟아지는 밤하늘 아래

[Verse 1]
작은 발걸음 모험이 시작돼
낯선 세계 문이 열리고 있어

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Verse 2]
힘든 날도 함께 이겨낼 거야
웃음소리 가득한 이 길 위에서

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""

results = []  # (program, var_id, var_name, passed, detail)


def record(program, var_id, var_name, checks):
    """checks: [(설명, 통과여부, 상세)] — 전부 통과해야 변수 통과."""
    passed = all(c[1] for c in checks)
    detail = "; ".join(f"{'OK' if c[1] else 'NG'} {c[0]}" + (f" [{c[2]}]" if c[2] and not c[1] else "")
                       for c in checks)
    results.append((program, var_id, var_name, passed, detail))
    return passed


def run(cmd, stdin_data=None):
    p = subprocess.run(cmd, capture_output=True, text=True, input=stdin_data,
                       stdin=subprocess.DEVNULL if stdin_data is None else None)
    return p.returncode, p.stdout, p.stderr


def run_checker(tmp, lyrics_text, style=GOOD_STYLE, strict=False, name="case.txt"):
    f = Path(tmp) / name
    f.write_text(lyrics_text, encoding="utf-8")
    cmd = [sys.executable, str(SUNO), str(f), "--style", style, "--json"]
    if strict:
        cmd.append("--strict")
    rc, out, err = run(cmd)
    try:
        payload = json.loads(out)
    except json.JSONDecodeError:
        return rc, None, out + err
    return rc, payload, out


def codes(payload):
    return [i["code"] for i in payload["issues"]] if payload else []


def levels(payload, code):
    return [i["level"] for i in payload["issues"] if i["code"] == code] if payload else []


# ---------------------------------------------------------------- suno_checker
def test_suno(tmp):
    # S1 [Verse] 누락
    lyrics = """[Intro]
밤하늘 아래

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""
    rc, p, _ = run_checker(tmp, lyrics, name="s1.txt")
    record("suno_checker", "S1", "[Verse] 누락 감지", [
        ("종료 코드 1", rc == 1, f"rc={rc}"),
        ("MISSING_VERSE ERROR", "ERROR" in levels(p, "MISSING_VERSE"), str(codes(p))),
        ("MISSING_CHORUS 오탐 없음", "MISSING_CHORUS" not in codes(p), str(codes(p))),
    ])

    # S2 [Chorus] 누락
    lyrics = """[Intro]
밤하늘 아래

[Verse 1]
작은 발걸음 모험이 시작돼

[Verse 2]
힘든 날도 함께 이겨낼 거야

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""
    rc, p, _ = run_checker(tmp, lyrics, name="s2.txt")
    record("suno_checker", "S2", "[Chorus] 누락 감지", [
        ("종료 코드 1", rc == 1, f"rc={rc}"),
        ("MISSING_CHORUS ERROR", "ERROR" in levels(p, "MISSING_CHORUS"), str(codes(p))),
        ("MISSING_VERSE 오탐 없음", "MISSING_VERSE" not in codes(p), str(codes(p))),
    ])

    # S3 긴 줄 (100자 초과 ERROR + 70자 경계 WARN)
    long_line = ("끝없이 이어지는 이 문장을 어디에서 끊어야 할지 모르겠는 밤에 "
                 "혼자 앉아 별을 세며 너를 기다리는 마음을 담아 길게 써내려간 가사 한 줄이야 "
                 "오늘도 내일도 변함없이 너를 향해 달려가는 이 마음을 멈출 수가 없어")
    assert len(long_line) > 100, len(long_line)
    lyrics = BASE_LYRICS.replace("낯선 세계 문이 열리고 있어", long_line)
    long_no = lyrics.splitlines().index(long_line) + 1
    rc, p, _ = run_checker(tmp, lyrics, name="s3a.txt")
    warn_line = "가" * 70
    lyrics2 = BASE_LYRICS.replace("낯선 세계 문이 열리고 있어", warn_line)
    rc2, p2, _ = run_checker(tmp, lyrics2, name="s3b.txt")
    record("suno_checker", "S3", "긴 줄 감지 (100자+ ERROR / 70자 WARN 경계)", [
        ("100자+ 종료 코드 1", rc == 1, f"rc={rc}"),
        ("LONG_LINE ERROR", "ERROR" in levels(p, "LONG_LINE"), str(codes(p))),
        ("긴 줄 행 번호 정확", p and long_no in p["stats"]["long_lines"],
         f"expected={long_no} got={p['stats']['long_lines'] if p else None}"),
        ("70자 줄은 WARN만·종료 0", rc2 == 0 and "WARN" in levels(p2, "LONG_LINE_WARN"),
         f"rc={rc2} codes={codes(p2)}"),
    ])

    # S4 후렴 1회 (기본 WARN / strict ERROR)
    lyrics = """[Intro]
밤하늘 아래

[Verse 1]
작은 발걸음 모험이 시작돼

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""
    rc, p, _ = run_checker(tmp, lyrics, name="s4a.txt")
    rc_s, p_s, _ = run_checker(tmp, lyrics, strict=True, name="s4b.txt")
    record("suno_checker", "S4", "후렴 1회 부족 감지 (기본 WARN / --strict ERROR)", [
        ("기본 모드 CHORUS_REPEAT WARN·종료 0", rc == 0 and "WARN" in levels(p, "CHORUS_REPEAT"),
         f"rc={rc} codes={codes(p)}"),
        ("strict 모드 ERROR·종료 1", rc_s == 1 and "ERROR" in levels(p_s, "CHORUS_REPEAT"),
         f"rc={rc_s} codes={codes(p_s)}"),
    ])

    # S5 스타일 태그 중복 (대소문자·하이픈 변형 포함)
    rc, p, _ = run_checker(tmp, BASE_LYRICS, style="k-pop, K-Pop, kpop, female vocal", name="s5.txt")
    record("suno_checker", "S5", "스타일 태그 중복 감지 (K-Pop/kpop 변형 포함)", [
        ("종료 코드 1", rc == 1, f"rc={rc}"),
        ("STYLE_TAG_DUP ERROR", "ERROR" in levels(p, "STYLE_TAG_DUP"), str(codes(p))),
    ])

    # S6 male↔female 충돌 (vocal/voice 변형)
    rc_a, p_a, _ = run_checker(tmp, BASE_LYRICS, style="male vocal, female vocal, k-pop", name="s6a.txt")
    rc_b, p_b, _ = run_checker(tmp, BASE_LYRICS, style="male voice, female voice, ballad", name="s6b.txt")
    record("suno_checker", "S6", "male↔female 보컬 충돌 감지 (voice 변형 포함)", [
        ("male/female vocal 충돌·종료 1", rc_a == 1 and "ERROR" in levels(p_a, "STYLE_CONFLICT"),
         f"rc={rc_a} codes={codes(p_a)}"),
        ("male/female voice 충돌·종료 1", rc_b == 1 and "ERROR" in levels(p_b, "STYLE_CONFLICT"),
         f"rc={rc_b} codes={codes(p_b)}"),
    ])

    # S7 instrumental↔vocal 충돌
    rc_a, p_a, _ = run_checker(tmp, BASE_LYRICS, style="instrumental, female vocal, piano", name="s7a.txt")
    rc_b, p_b, _ = run_checker(tmp, BASE_LYRICS, style="no vocals, singing, piano", name="s7b.txt")
    rc_c, p_c, _ = run_checker(tmp, BASE_LYRICS, style="instrumental, piano, calm", name="s7c.txt")
    rc_d, p_d, _ = run_checker(tmp, BASE_LYRICS, style="no vocals, piano, calm", name="s7d.txt")
    record("suno_checker", "S7", "instrumental↔vocal 충돌 감지", [
        ("instrumental+female vocal 충돌", rc_a == 1 and "ERROR" in levels(p_a, "STYLE_CONFLICT"),
         f"rc={rc_a} codes={codes(p_a)}"),
        ("no vocals+singing 충돌", rc_b == 1 and "ERROR" in levels(p_b, "STYLE_CONFLICT"),
         f"rc={rc_b} codes={codes(p_b)}"),
        ("instrumental 단독은 오탐 없음", rc_c == 0 and "STYLE_CONFLICT" not in codes(p_c),
         f"rc={rc_c} codes={codes(p_c)}"),
        ("no vocals 단독은 오탐 없음 (부정 태그 내 vocals 오인 방지)",
         rc_d == 0 and "STYLE_CONFLICT" not in codes(p_d), f"rc={rc_d} codes={codes(p_d)}"),
    ])

    # S8 실존 아티스트 언급 (가사 + 스타일)
    lyrics = BASE_LYRICS.replace("작은 발걸음 모험이 시작돼", "BTS처럼 빛나고 싶은 마음으로 시작돼")
    rc, p, _ = run_checker(tmp, lyrics, style="k-pop, in the style of Taylor Swift", name="s8.txt")
    record("suno_checker", "S8", "실존 아티스트 언급 감지 (가사 BTS + 스타일 Taylor Swift)", [
        ("종료 코드 1", rc == 1, f"rc={rc}"),
        ("가사 ARTIST_MENTION", "ERROR" in levels(p, "ARTIST_MENTION"), str(codes(p))),
        ("스타일 ARTIST_MENTION_STYLE", "ERROR" in levels(p, "ARTIST_MENTION_STYLE"), str(codes(p))),
    ])

    # S9 빈 가사 (완전 빈 파일 / 공백만 / 태그만)
    rc_a, p_a, _ = run_checker(tmp, "", name="s9a.txt")
    rc_b, p_b, _ = run_checker(tmp, "   \n\n  \n", name="s9b.txt")
    rc_c, p_c, _ = run_checker(tmp, "[Intro]\n[Verse 1]\n[Chorus]\n[Chorus]\n[Bridge]\n[Outro]\n", name="s9c.txt")
    record("suno_checker", "S9", "빈 가사 감지 (빈 파일·공백만·태그만)", [
        ("빈 파일 EMPTY_LYRICS·종료 1", rc_a == 1 and "ERROR" in levels(p_a, "EMPTY_LYRICS"),
         f"rc={rc_a} codes={codes(p_a)}"),
        ("공백만 EMPTY_LYRICS·종료 1", rc_b == 1 and "ERROR" in levels(p_b, "EMPTY_LYRICS"),
         f"rc={rc_b} codes={codes(p_b)}"),
        ("태그만 있는 가사 ERROR·종료 1", rc_c == 1 and "ERROR" in levels(p_c, "NO_LYRICS_CONTENT"),
         f"rc={rc_c} codes={codes(p_c)}"),
    ])

    # S10 정상 통과·오탐 없음 (정상 샘플 / Final Chorus / 인라인 태그 / 일반명사 queen / 콜론 태그)
    good_text = GOOD_LYRICS.read_text(encoding="utf-8")
    rc_a, p_a, _ = run_checker(tmp, good_text, style=GOOD_STYLE, name="s10a.txt")
    errs_a = [i for i in p_a["issues"] if i["level"] == "ERROR"] if p_a else ["parse fail"]

    final_lyrics = """[Intro]
밤하늘 아래

[Verse 1]
작은 발걸음 모험이 시작돼

[Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Verse 2]
힘든 날도 함께 이겨낼 거야

[Final Chorus]
별빛 원정대 함께 가자
끝없는 하늘 저 너머로

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""
    rc_b, p_b, _ = run_checker(tmp, final_lyrics, strict=True, name="s10b.txt")

    inline_lyrics = """[Intro] 별빛이 쏟아지는 밤하늘 아래
[Verse 1] 작은 발걸음 모험이 시작돼
낯선 세계 문이 열리고 있어
[Chorus] 별빛 원정대 함께 가자
끝없는 하늘 저 너머로
[Verse 2] 힘든 날도 함께 이겨낼 거야
[Chorus] 별빛 원정대 함께 가자
끝없는 하늘 저 너머로
[Bridge] 잠시 멈춰 하늘을 올려봐
[Outro] 영원히 빛나는 우리의 노래
"""
    rc_c, p_c, _ = run_checker(tmp, inline_lyrics, strict=True, name="s10c.txt")

    queen_lyrics = BASE_LYRICS.replace("작은 발걸음 모험이 시작돼", "queen of the starlight, we sail tonight")
    rc_d, p_d, _ = run_checker(tmp, queen_lyrics, style="k-pop, female vocal, upbeat", name="s10d.txt")

    colon_lyrics = BASE_LYRICS.replace("[Verse 1]", "[Verse 1: 도입]").replace("[Verse 2]", "[Verse 2: 전개]")
    rc_e, p_e, _ = run_checker(tmp, colon_lyrics, name="s10e.txt")

    record("suno_checker", "S10", "정상 가사 통과·오탐 없음", [
        ("정상 샘플 PASS·ERROR 0", rc_a == 0 and not errs_a, f"rc={rc_a} errs={errs_a}"),
        ("[Final Chorus] 후렴 인정 (strict 통과·후렴 2회)",
         rc_b == 0 and p_b and p_b["stats"]["chorus_count"] == 2 and "CHORUS_REPEAT" not in codes(p_b),
         f"rc={rc_b} chorus={p_b['stats']['chorus_count'] if p_b else None} codes={codes(p_b)}"),
        ("인라인 태그 [Chorus] 가사 형식 통과",
         rc_c == 0 and "MISSING_CHORUS" not in codes(p_c) and "MISSING_VERSE" not in codes(p_c),
         f"rc={rc_c} codes={codes(p_c)}"),
        ("소문자 일반명사 queen 오탐 없음 + female vocal 단독 충돌 오탐 없음",
         rc_d == 0 and "ARTIST_MENTION" not in codes(p_d) and "STYLE_CONFLICT" not in codes(p_d),
         f"rc={rc_d} codes={codes(p_d)}"),
        ("[Verse 1: 도입] 콜론 태그 인정 (Verse 2개로 집계·UNKNOWN 없음)",
         rc_e == 0 and "MISSING_VERSE" not in codes(p_e) and "UNKNOWN_TAG" not in codes(p_e)
         and p_e and p_e["stats"]["tag_counts"].get("verse") == 2,
         f"rc={rc_e} codes={codes(p_e)} tags={p_e['stats']['tag_counts'] if p_e else None}"),
    ])

    # 복합 메가 케이스: 여러 결함이 한 입력에 공존할 때 한 번의 실행으로 전부 잡는지 (마스킹 검사)
    mega_long = long_line
    mega = f"""[Intro]
밤하늘 아래

[Chorus]
{mega_long}
BTS처럼 빛나고 싶어

[Bridge]
잠시 멈춰 하늘을 올려봐

[Outro]
영원히 빛나는 우리의 노래
"""
    rc, p, _ = run_checker(tmp, mega,
                           style="k-pop, k-pop, male vocal, female vocal, instrumental, Taylor Swift style",
                           strict=True, name="mega.txt")
    need = {"MISSING_VERSE", "LONG_LINE", "CHORUS_REPEAT", "STYLE_TAG_DUP",
            "STYLE_CONFLICT", "ARTIST_MENTION", "ARTIST_MENTION_STYLE"}
    got = set(codes(p))
    n_conflict = codes(p).count("STYLE_CONFLICT")
    record("suno_checker", "S-C", "복합 메가 케이스 (결함 공존 시 단일 실행 전수 감지)", [
        ("종료 코드 1", rc == 1, f"rc={rc}"),
        ("필수 코드 전부 감지", need <= got, f"누락={sorted(need - got)} 전체={sorted(got)}"),
        ("STYLE_CONFLICT 2건 이상 (male/female + instrumental/vocal)", n_conflict >= 2, f"n={n_conflict}"),
    ])


# ---------------------------------------------------------------- music_archive
def test_archive(tmp):
    db = Path(tmp) / "test_music_archive.db"

    def arc(*args, stdin_devnull=True):
        return run([sys.executable, str(ARCHIVE), "--db", str(db), *args])

    def total():
        rc, out, _ = arc("stats")
        for line in out.splitlines():
            if line.startswith("총 곡 수:"):
                return int(line.split(":")[1].strip())
        return -1

    def add_json(*args):
        rc, out, err = arc("add", *args, "--json")
        try:
            return rc, json.loads(out), out + err
        except json.JSONDecodeError:
            return rc, None, out + err

    # --- 실행 순서: M2(빈 DB 거부) → M6(등록) → M3 → M7 → M8 → M4 → M1 → M5 → M10 → M9
    # M2 필수 필드 누락·빈 제목
    rc_a, _, _ = arc("add", "--genre", "K-pop")
    rc_b, _, err_b = arc("add", "--title", "   ")
    record("music_archive", "M2", "필수 필드 누락·빈 제목 등록 거부", [
        ("--title 누락 시 종료 2", rc_a == 2, f"rc={rc_a}"),
        ("공백 제목 종료 2", rc_b == 2, f"rc={rc_b} err={err_b.strip()[:80]}"),
        ("거부 후 DB 건수 0 유지", total() == 0, f"total={total()}"),
    ])

    # M6 정상 등록·조회 라운드트립
    rc_a, song_a, raw_a = add_json(
        "--title", "별빛 원정대", "--genre", "K-pop",
        "--lyrics-file", str(GOOD_LYRICS),
        "--prompt", "k-pop, female vocal, upbeat, bright synth, adventure",
        "--mood", "신나는 모험", "--bpm", "128", "--date", "2026-12-16",
        "--link", "https://suno.com/song/sample-starlight")
    rc_b, song_b, raw_b = add_json(
        "--title", "달빛 서재", "--genre", "Ballad",
        "--lyrics", "[Verse]\n달빛 아래 앉아 책을 펼치면\n[Chorus]\n조용한 밤의 이야기",
        "--prompt", "ballad, piano, female vocal", "--bpm", "72", "--date", "2026-12-15")
    id_a = song_a["id"] if song_a else -1
    id_b = song_b["id"] if song_b else -1
    rc_show, out_show, _ = arc("show", str(id_a), "--json")
    shown = json.loads(out_show) if rc_show == 0 else {}
    rc_list, out_list, _ = arc("list", "--genre", "Ballad", "--json")
    ballads = json.loads(out_list) if rc_list == 0 else []
    record("music_archive", "M6", "정상 등록·조회 라운드트립 (JSON 순수 출력·요약 자동생성)", [
        ("add --json 순수 JSON 파싱·필드 보존",
         rc_a == 0 and song_a and song_a["title"] == "별빛 원정대" and song_a["bpm"] == 128
         and song_a["created_date"] == "2026-12-16", f"rc={rc_a} raw={raw_a[:120]}"),
        ("요약 미입력 시 가사에서 자동 생성", bool(song_b and song_b["lyrics_summary"]),
         f"summary={song_b['lyrics_summary'] if song_b else None}"),
        ("show --json 필드 일치", shown.get("id") == id_a and shown.get("genre") == "K-pop",
         f"shown={shown.get('id')},{shown.get('genre')}"),
        ("list --genre 필터 정확", len(ballads) == 1 and ballads[0]["id"] == id_b,
         f"ballads={[b['id'] for b in ballads]}"),
        ("stats 총 2곡", total() == 2, f"total={total()}"),
    ])

    # M3 중복 제목 (동일 제목+동일 제작일)
    rc_dup, _, _ = arc("add", "--title", "별빛 원정대", "--genre", "K-pop", "--date", "2026-12-16")
    total_after_dup = total()
    rc_diff, song_diff, _ = add_json("--title", "별빛 원정대", "--genre", "K-pop", "--date", "2026-12-20")
    rc_allow, song_allow, _ = add_json("--title", "별빛 원정대", "--genre", "K-pop",
                                       "--date", "2026-12-16", "--allow-duplicate")
    # 이후 검사를 위해 추가분 정리
    for s in (song_diff, song_allow):
        if s:
            arc("delete", str(s["id"]), "--yes")
    record("music_archive", "M3", "중복 제목 처리 (동일 제목+제작일 거부 / 날짜 다르면 허용 / --allow-duplicate)", [
        ("동일 제목+제작일 재등록 종료 2", rc_dup == 2, f"rc={rc_dup}"),
        ("거부 후 건수 불변", total_after_dup == 2, f"total={total_after_dup}"),
        ("제작일 다르면 허용", rc_diff == 0 and song_diff is not None, f"rc={rc_diff}"),
        ("--allow-duplicate 허용", rc_allow == 0 and song_allow is not None, f"rc={rc_allow}"),
    ])

    # M7 없는 가사 파일
    rc, _, _ = arc("add", "--title", "유령곡", "--lyrics-file", str(Path(tmp) / "nope.txt"))
    record("music_archive", "M7", "없는 가사 파일 등록 거부·DB 무오염", [
        ("종료 코드 2", rc == 2, f"rc={rc}"),
        ("건수 불변", total() == 2, f"total={total()}"),
    ])

    # M8 잘못된 입력값 (날짜·BPM·limit)
    cases = [
        ("날짜 2026-13-45", arc("add", "--title", "x", "--date", "2026-13-45")[0]),
        ("날짜 2026/12/16", arc("add", "--title", "x", "--date", "2026/12/16")[0]),
        ("BPM 0", arc("add", "--title", "x", "--bpm", "0")[0]),
        ("BPM 9999", arc("add", "--title", "x", "--bpm", "9999")[0]),
        ("BPM -5", arc("add", "--title", "x", "--bpm", "-5")[0]),
        ("list --limit 0", arc("list", "--limit", "0")[0]),
    ]
    record("music_archive", "M8", "잘못된 입력값 거부 (날짜·BPM·limit)", [
        (name + " 종료 2", rc == 2, f"rc={rc}") for name, rc in cases
    ] + [("전부 거부 후 건수 불변", total() == 2, f"total={total()}")])

    # M4 검색 무결과 + 와일드카드 리터럴
    rc_a, out_a, _ = arc("search", "없는키워드xyz")
    rc_b, out_b, _ = arc("search", "%", "--json")
    rc_c, out_c, _ = arc("search", "_", "--json")
    rc_d, out_d, _ = arc("search", "별빛", "--json")
    def jlen(out):
        try:
            return len(json.loads(out))
        except json.JSONDecodeError:
            return -1
    record("music_archive", "M4", "검색 무결과·와일드카드 리터럴 처리", [
        ("없는 키워드: 종료 0·무결과 안내", rc_a == 0 and "검색 결과 없음" in out_a, f"rc={rc_a}"),
        ("'%' 검색은 리터럴 0건", rc_b == 0 and jlen(out_b) == 0, f"rc={rc_b} n={jlen(out_b)}"),
        ("'_' 검색은 리터럴 0건", rc_c == 0 and jlen(out_c) == 0, f"rc={rc_c} n={jlen(out_c)}"),
        ("정상 키워드 '별빛' 1건 (양성 대조)", rc_d == 0 and jlen(out_d) == 1, f"rc={rc_d} n={jlen(out_d)}"),
    ])

    # M1 없는 ID
    rcs = {cmd: arc(cmd, "999", *(["--yes"] if cmd == "delete" else []))[0]
           for cmd in ("show", "sns", "release-kit", "delete")}
    record("music_archive", "M1", "없는 ID 조회·삭제·SNS·릴리즈 킷 종료 1", [
        (f"{cmd} 999 종료 1", rc == 1, f"rc={rc}") for cmd, rc in rcs.items()
    ])

    # M5 릴리즈 킷 생성
    kit = Path(tmp) / "kit_a.md"
    rc_a, _, _ = arc("release-kit", str(id_a), "--out", str(kit))
    kit_text = kit.read_text(encoding="utf-8") if kit.exists() else ""
    kitdir = Path(tmp) / "kits"
    rc_b, _, _ = arc("release-kit", str(id_a), "--out", str(kitdir) + "/")
    dir_files = list(kitdir.glob(f"release_kit_{id_a}_*.md")) if kitdir.exists() else []
    record("music_archive", "M5", "릴리즈 킷 생성 (파일·필수 섹션·폴더 파일명 규칙)", [
        ("파일 생성·종료 0", rc_a == 0 and kit.exists(), f"rc={rc_a}"),
        ("제목·SNS 섹션·해시태그·프롬프트 포함",
         all(s in kit_text for s in ("별빛 원정대", "## SNS 소개 문구", "#루루크루",
                                     "k-pop, female vocal, upbeat, bright synth, adventure")),
         f"len={len(kit_text)}"),
        ("폴더 지정 시 release_kit_<id>_<제목>.md", rc_b == 0 and len(dir_files) == 1,
         f"rc={rc_b} files={[f.name for f in dir_files]}"),
    ])

    # M10 SNS 문구 생성
    rc_a, out_a, _ = arc("sns", str(id_a), "--platform", "all")
    rc_b, out_b, _ = arc("sns", str(id_a), "--platform", "twitter")
    tw_body = ""
    if "===== twitter =====" in out_b:
        tw_body = out_b.split("===== twitter =====")[1].split("해시태그:")[0].strip()
    record("music_archive", "M10", "SNS 문구 생성 (4개 플랫폼·해시태그·트위터 280자)", [
        ("all: 4개 플랫폼 섹션 존재",
         rc_a == 0 and all(f"===== {p} =====" in out_a for p in ("instagram", "youtube", "twitter", "tiktok")),
         f"rc={rc_a}"),
        ("제목·제목 해시태그 포함", "별빛 원정대" in out_a and "#별빛원정대" in out_a, ""),
        ("트위터 본문 280자 이하", 0 < len(tw_body) <= 280, f"len={len(tw_body)}"),
    ])

    # M9 삭제 동작 (정상 삭제 / 재삭제 / 확인 프롬프트 EOF 취소)
    rc_a, _, _ = arc("delete", str(id_b), "--yes")
    rc_show_b, _, _ = arc("show", str(id_b))
    rc_again, _, _ = arc("delete", str(id_b), "--yes")
    p = subprocess.run([sys.executable, str(ARCHIVE), "--db", str(db), "delete", str(id_a)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    rc_show_a, _, _ = arc("show", str(id_a))
    record("music_archive", "M9", "삭제 동작 (삭제 후 조회 불가·EOF 시 취소·보존)", [
        ("--yes 삭제 종료 0", rc_a == 0, f"rc={rc_a}"),
        ("삭제 후 show 종료 1", rc_show_b == 1, f"rc={rc_show_b}"),
        ("재삭제 종료 1", rc_again == 1, f"rc={rc_again}"),
        ("확인 프롬프트 EOF: 취소·종료 0·곡 보존",
         p.returncode == 0 and "취소" in p.stdout and rc_show_a == 0,
         f"rc={p.returncode} out={p.stdout.strip()[:60]} err={p.stderr.strip()[:80]} show_rc={rc_show_a}"),
    ])


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else "(없음)"


def main():
    ap = argparse.ArgumentParser(description="음악·콘텐츠부 강화 검수 복합 테스트")
    ap.add_argument("--verbose", action="store_true", help="실패 상세 출력")
    args = ap.parse_args()

    real_hash_before = sha256(REAL_DB)
    with tempfile.TemporaryDirectory(prefix="music_composite_") as tmp:
        test_suno(tmp)
        test_archive(tmp)
    real_hash_after = sha256(REAL_DB)

    print("=" * 72)
    print("루루 크루 음악·콘텐츠부 강화 검수 — 복합 테스트 결과")
    print("=" * 72)
    order = {"suno_checker": 0, "music_archive": 1}
    for program, var_id, var_name, passed, detail in sorted(results, key=lambda r: (order[r[0]], r[1])):
        print(f"[{'PASS' if passed else 'FAIL'}] {program} {var_id} {var_name}")
        if args.verbose or not passed:
            print(f"       {detail}")
    suno = [r for r in results if r[0] == "suno_checker"]
    arch = [r for r in results if r[0] == "music_archive"]
    suno_pass = sum(1 for r in suno if r[3])
    arch_pass = sum(1 for r in arch if r[3])
    db_ok = real_hash_before == real_hash_after
    print("-" * 72)
    print(f"suno_checker : {suno_pass}/{len(suno)} 변수 통과 (S1~S10 + 복합 메가 S-C)")
    print(f"music_archive: {arch_pass}/{len(arch)} 변수 통과 (M1~M10)")
    print(f"실제 DB 무오염: {'확인' if db_ok else '오염됨!'} (sha256 전후 {'동일' if db_ok else '변경'})")
    all_pass = suno_pass == len(suno) and arch_pass == len(arch) and db_ok
    print(f"최종 판정: {'PASS — 강화 검수 프로토콜 통과' if all_pass else 'FAIL — 통과 불가, 강화 후 재검사 필요'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
