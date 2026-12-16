#!/usr/bin/env python3
"""test_composite.py — Suno 프롬프트 토너먼트 강화 검수 복합 테스트 세트.

강화 검수 프로토콜: 테스트 변수 10가지를 하나의 복합 실행으로 전부 검사한다.
정상 케이스와 경계 케이스를 섞어 오탐·누락을 함께 확인하며, 10가지 전부
통과해야 PASS다. 하나라도 실패하면 기능을 강화한 뒤 전체를 다시 검사한다.

변수:
  T1 변형 수 정확성 (8/12/16 정확 생성, 7/17 거부)
  T2 중복 변형 없음 (시그니처·스타일 프롬프트 유일, 비원본은 원본과 최소 1요소 상이)
  T3 익명 라벨 유일성 (A~P 순열, 원본 정확히 1개, 라벨 재배정 기록)
  T4 HTML 투표 페이지 (필수 요소·타이머·내보내기·수동 업로드 안내 + 블라인드 누출 없음 + 대진 커버리지)
  T5 Elo 계산 정확성 (수동 계산 하드코딩 대조)
  T6 동점 처리 (무승부 0.5점, 동률 레이팅 무변화, 순위 타이브레이크 결정성)
  T7 교배 결과 요소 혼합 검증 (양쪽 부모 요소 상속·부모와 상이·엘리트 부모)
  T8 돌연변이 발생 검증 (정확히 1요소 치환·풀 내 값·엘리트 무변경 보존)
  T9 기여도 리포트 생성 (우승 요소 승률 정확 판정·단일값 카테고리 판정 불가 표기)
  T10 깨진 입력 처리 (잘못된 JSON·없는 파일·미지 라벨·자기 대결·빈 결과 → 종료 2, 트레이스백 없음)

사용법: python3 test_composite.py [--verbose]  (종료 코드 0=전부 통과, 1=실패 있음)
"""
import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE / "tournament.py"
sys.path.insert(0, str(HERE))
import tournament as T  # noqa: E402

BASE = {
    "title": "별빛 원정대 토너먼트",
    "lyrics_theme": "별을 향한 모험과 우정",
    "elements": {"genre": "k-pop", "mood": "upbeat", "instrument": "bright synth",
                 "vocal": "female vocal", "tempo": "fast tempo",
                 "texture": "polished production"},
}

results = []


def record(var_id, var_name, checks):
    passed = all(c[1] for c in checks)
    detail = "; ".join(f"{'OK' if c[1] else 'NG'} {c[0]}" + (f" [{c[2]}]" if c[2] and not c[1] else "")
                       for c in checks)
    results.append((var_id, var_name, passed, detail))
    return passed


def run(*args):
    p = subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def write_json(path, payload):
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def sig(v):
    return tuple(v["elements"].get(c, "") for c in T.CATEGORY_ORDER)


def make_variants(tmp, n=12, seed=42, name="variants.json"):
    base_path = write_json(Path(tmp) / "base.json", BASE)
    out = str(Path(tmp) / name)
    rc, so, se = run("variants", base_path, "-n", str(n), "--seed", str(seed), "-o", out)
    data = json.loads(Path(out).read_text(encoding="utf-8")) if rc == 0 else None
    return rc, data, out, so + se


def main():
    ap = argparse.ArgumentParser(description="프롬프트 토너먼트 강화 검수 복합 테스트")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    with tempfile.TemporaryDirectory(prefix="tournament_composite_") as tmp:
        # ---------------- T1 변형 수 정확성
        counts = {}
        for n in (8, 12, 16):
            rc, data, _o, _s = make_variants(tmp, n=n, name=f"v{n}.json")
            counts[n] = (rc, len(data["variants"]) if data else -1)
        rc7, _, _, _ = make_variants(tmp, n=7, name="v7.json")
        rc17, _, _, _ = make_variants(tmp, n=17, name="v17.json")
        rc, data12, v12_path, _ = make_variants(tmp, n=12)
        record("T1", "변형 수 정확성 (8/12/16 정확·7/17 거부)", [
            ("n=8 → 8개·종료 0", counts[8] == (0, 8), str(counts[8])),
            ("n=12 → 12개·종료 0", counts[12] == (0, 12), str(counts[12])),
            ("n=16 → 16개·종료 0", counts[16] == (0, 16), str(counts[16])),
            ("n=7 거부 종료 2", rc7 == 2, f"rc={rc7}"),
            ("n=17 거부 종료 2", rc17 == 2, f"rc={rc17}"),
        ])

        # ---------------- T2 중복 변형 없음
        vs = data12["variants"]
        sigs = [sig(v) for v in vs]
        styles = [v["style_prompt"] for v in vs]
        base_v = next(v for v in vs if v["is_base"])
        non_base_differ = all(sig(v) != sig(base_v) for v in vs if not v["is_base"])
        changed_ok = all(
            set(v["changed"].keys()) == {c for c in T.CATEGORY_ORDER
                                         if v["elements"][c] != BASE["elements"][c]}
            for v in vs if not v["is_base"])
        record("T2", "중복 변형 없음·치환 기록 정확", [
            ("요소 시그니처 12개 전부 유일", len(set(sigs)) == 12, f"uniq={len(set(sigs))}"),
            ("스타일 프롬프트 전부 유일", len(set(styles)) == 12, f"uniq={len(set(styles))}"),
            ("비원본 변형은 원본과 최소 1요소 상이", non_base_differ, ""),
            ("changed 기록이 실제 치환과 일치", changed_ok, ""),
            ("스타일 충돌 조합 없음 (ballad+fast 등)", all(T.is_conflicting(v["elements"]) is None for v in vs), ""),
        ])

        # ---------------- T3 익명 라벨 유일성
        labels = [v["label"] for v in vs]
        ids = [v["id"] for v in vs]
        record("T3", "익명 라벨 유일성 (A~L 순열·원본 1개)", [
            ("라벨 집합 = A~L", sorted(labels) == list("ABCDEFGHIJKL"), str(sorted(labels))),
            ("라벨 중복 없음", len(set(labels)) == 12, ""),
            ("변형 id 유일", len(set(ids)) == 12, ""),
            ("원본(is_base) 정확히 1개", sum(1 for v in vs if v["is_base"]) == 1, ""),
            ("원본 요소가 기본 프롬프트와 동일", base_v["elements"] == BASE["elements"], ""),
            ("라벨 순서로 정렬되어 기록됨", labels == sorted(labels), str(labels)),
        ])

        # ---------------- T4 HTML 투표 페이지
        html_path = str(Path(tmp) / "vote.html")
        rc, so, se = run("page", v12_path, "-o", html_path)
        page = Path(html_path).read_text(encoding="utf-8") if rc == 0 else ""
        schedule = T.build_schedule([v["label"] for v in vs], 3, 42)
        cov = Counter(lab for pair in schedule for lab in pair)
        leaked = [v["style_prompt"] for v in vs if v["style_prompt"] in page]
        leaked_vals = [val for v in vs for val in v["elements"].values() if val in page]
        record("T4", "HTML 생성·필수 요소·블라인드 무누출·대진 커버리지", [
            ("종료 0·파일 생성", rc == 0 and Path(html_path).exists(), f"rc={rc} {se[:80]}"),
            ("최소 청취 4초 안내+타이머 로직", "최소 청취" in page and "MIN_LISTEN = 4" in page
             and "timer-left" in page and "청취" in page, ""),
            ("투표 버튼 3종 (왼쪽/무승부/오른쪽)", all(s in page for s in
             ("btn-left", "btn-draw", "btn-right", "무승부")), ""),
            ("JSON 내보내기 다운로드+복사", "results.json 다운로드" in page and "JSON 복사" in page
             and "exportPayload" in page, ""),
            ("수동 업로드 전제·Suno API 부재 명시", "수동 업로드" in page and "Suno에는 공식 API가 없어" in page, ""),
            ("라벨별 파일 업로드 입력 12개", page.count('type="file"') == 12,
             f"n={page.count('type=file')}"),
            ("블라인드: 스타일 프롬프트 누출 없음", not leaked, str(leaked[:1])),
            ("블라인드: 요소값 누출 없음", not leaked_vals, str(leaked_vals[:3])),
            ("대진 커버리지: 전 라벨 3경기씩", len(schedule) == 18 and all(c == 3 for c in cov.values()),
             f"matches={len(schedule)} cov={dict(cov)}"),
        ])

        # ---------------- T5 Elo 계산 정확성 (수동 대조 하드코딩)
        # A>B, A>B, C>A (초기 1500, K=32)
        # 수동 계산: M1 1516/1484 → M2 1530.53/1469.47 → M3 C 1517.40, A 1513.13, B 1469.47
        res5 = write_json(Path(tmp) / "res5.json", {"matches": [
            {"a": "A", "b": "B", "winner": "A"},
            {"a": "A", "b": "B", "winner": "A"},
            {"a": "C", "b": "A", "winner": "C"}]})
        rc, so, se = run("elo", res5, "--json")
        try:
            elo5 = {s["label"]: s for s in json.loads(so)["ranking"]}
        except Exception:
            elo5 = {}
        def close(lab, expected):
            return lab in elo5 and abs(elo5[lab]["rating"] - expected) < 0.05
        order5 = [s["label"] for s in json.loads(so)["ranking"]] if elo5 else []
        record("T5", "Elo 계산 정확성 (수동 계산 대조)", [
            ("종료 0·JSON 파싱", rc == 0 and bool(elo5), f"rc={rc} {se[:80]}"),
            ("C = 1517.40", close("C", 1517.40), str(elo5.get("C", {}).get("rating"))),
            ("A = 1513.13", close("A", 1513.13), str(elo5.get("A", {}).get("rating"))),
            ("B = 1469.47", close("B", 1469.47), str(elo5.get("B", {}).get("rating"))),
            ("순위 C>A>B", order5 == ["C", "A", "B"], str(order5)),
            ("승패 기록 A 2승1패·C 1승", elo5.get("A", {}).get("wins") == 2
             and elo5.get("A", {}).get("losses") == 1 and elo5.get("C", {}).get("wins") == 1, ""),
        ])

        # ---------------- T6 동점 처리
        # A>B 후 A-B 무승부 → A 1514.53 / B 1485.47 (수동 계산). C-D 무승부 → 양쪽 1500 유지.
        res6 = write_json(Path(tmp) / "res6.json", {"matches": [
            {"a": "A", "b": "B", "winner": "A"},
            {"a": "A", "b": "B", "winner": "draw"},
            {"a": "C", "b": "D", "winner": "draw"}]})
        rc, so, se = run("elo", res6, "--json")
        try:
            rank6 = json.loads(so)["ranking"]
            elo6 = {s["label"]: s for s in rank6}
        except Exception:
            rank6, elo6 = [], {}
        order6 = [s["label"] for s in rank6]
        record("T6", "동점 처리 (무승부 0.5점·타이브레이크)", [
            ("A = 1514.53 (무승부로 하락)", "A" in elo6 and abs(elo6["A"]["rating"] - 1514.53) < 0.05,
             str(elo6.get("A", {}).get("rating"))),
            ("B = 1485.47 (무승부로 상승)", "B" in elo6 and abs(elo6["B"]["rating"] - 1485.47) < 0.05,
             str(elo6.get("B", {}).get("rating"))),
            ("동률 무승부 C=D=1500 유지", elo6.get("C", {}).get("rating") == 1500.0
             and elo6.get("D", {}).get("rating") == 1500.0, ""),
            ("무승부 기록 양쪽 반영", elo6.get("C", {}).get("draws") == 1
             and elo6.get("A", {}).get("draws") == 1, ""),
            ("동점 순위 결정성: C가 D보다 앞 (승수 동률→라벨순)", order6.index("C") < order6.index("D")
             if "C" in order6 and "D" in order6 else False, str(order6)),
            ("승률에 무승부 0.5 반영 (C=50%)", abs(elo6.get("C", {}).get("win_rate", -1) - 0.5) < 1e-9, ""),
        ])

        # ---------------- T7/T8 진화 검증용 맞춤 시나리오
        def mkvar(vid, label, **el):
            full = dict(BASE["elements"])
            full.update(el)
            return {"id": vid, "label": label, "elements": full,
                    "style_prompt": T.style_prompt_of(full), "changed": {},
                    "origin": "substitution", "parents": [], "is_base": False}
        custom = {
            "tournament_id": "t-test", "title": "진화 테스트", "generation": 1, "seed": 7,
            "extra_tags": [], "fixed": [],
            "pools": {c: T.dedup_keep([BASE["elements"][c]] + T.DEFAULT_POOLS[c])
                      for c in T.CATEGORY_ORDER},
            "variants": [
                mkvar("g1v01", "A"),
                mkvar("g1v02", "B", genre="rock", mood="energetic", instrument="electric guitar",
                      vocal="male vocal", texture="punchy mix"),
                mkvar("g1v03", "C", genre="ballad", mood="calm", instrument="piano",
                      tempo="slow tempo", texture="spacious reverb"),
                mkvar("g1v04", "D", genre="lofi", mood="dreamy", instrument="lo-fi drums",
                      vocal="instrumental", tempo="mid tempo", texture="vintage tape"),
                mkvar("g1v05", "E", mood="dreamy"),
                mkvar("g1v06", "F", instrument="piano"),
                mkvar("g1v07", "G", vocal="male vocal"),
                mkvar("g1v08", "H", tempo="mid tempo"),
            ],
        }
        custom_path = write_json(Path(tmp) / "custom_variants.json", custom)
        # A>B>C>D>E>F>G>H 서열이 되도록 전승 구조의 대결 결과
        order = list("ABCDEFGH")
        matches78 = []
        for i in range(len(order)):
            for j in range(i + 1, len(order)):
                matches78.append({"a": order[i], "b": order[j], "winner": order[i]})
        res78 = write_json(Path(tmp) / "res78.json", {"matches": matches78})
        gen2_path = str(Path(tmp) / "gen2.json")
        rc, so, se = run("evolve", res78, custom_path, "-n", "8", "--elites", "4",
                         "--seed", "7", "-o", gen2_path)
        gen2 = json.loads(Path(gen2_path).read_text(encoding="utf-8")) if rc == 0 else {"variants": []}
        by_id = {v["id"]: v for v in custom["variants"]}
        g2 = gen2["variants"]
        crosses = [v for v in g2 if v["origin"] == "crossover"]
        muts = [v for v in g2 if v["origin"] == "mutation"]
        elite_ids = {"g1v01", "g1v02", "g1v03", "g1v04"}

        def cross_ok(v):
            if len(v["parents"]) != 2 or not set(v["parents"]) <= elite_ids:
                return False
            p1, p2 = by_id[v["parents"][0]], by_id[v["parents"][1]]
            diffs = [c for c in T.CATEGORY_ORDER if p1["elements"][c] != p2["elements"][c]]
            inherit = all(v["elements"][c] in (p1["elements"][c], p2["elements"][c])
                          for c in T.CATEGORY_ORDER)
            from_p1 = any(v["elements"][c] == p1["elements"][c] for c in diffs)
            from_p2 = any(v["elements"][c] == p2["elements"][c] for c in diffs)
            differs_both = sig(v) != sig(p1) and sig(v) != sig(p2)
            return inherit and from_p1 and from_p2 and differs_both

        record("T7", "교배 결과 요소 혼합 검증", [
            ("evolve 종료 0·세대 2", rc == 0 and gen2.get("generation") == 2, f"rc={rc} {se[:80]}"),
            ("엘리트 A~D 선정", gen2.get("elites") == ["A", "B", "C", "D"], str(gen2.get("elites"))),
            ("교배 자손 1개 이상", len(crosses) >= 1, f"n={len(crosses)}"),
            ("교배 자손 전부: 양쪽 부모 요소 상속·양쪽에서 물려받음·부모와 상이",
             bool(crosses) and all(cross_ok(v) for v in crosses), ""),
            ("다음 세대 8개·시그니처 유일", len(g2) == 8 and len({sig(v) for v in g2}) == 8,
             f"n={len(g2)}"),
            ("다음 세대 라벨 A~H 재배정", sorted(v["label"] for v in g2) == list("ABCDEFGH"), ""),
        ])

        def mut_ok(v):
            if len(v["parents"]) != 1 or v["parents"][0] not in elite_ids:
                return False
            parent = by_id[v["parents"][0]]
            diffs = [c for c in T.CATEGORY_ORDER if v["elements"][c] != parent["elements"][c]]
            if len(diffs) != 1:
                return False
            cat = diffs[0]
            return (v["elements"][cat] in custom["pools"][cat]
                    and v["elements"][cat] != parent["elements"][cat]
                    and set(v["changed"].keys()) == {cat})

        elite_children = [v for v in g2 if v["origin"] == "elite"]
        elite_preserved = all(
            len(v["parents"]) == 1 and sig(v) == sig(by_id[v["parents"][0]])
            for v in elite_children)
        record("T8", "돌연변이 발생·엘리트 보존 검증", [
            ("돌연변이 자손 1개 이상", len(muts) >= 1, f"n={len(muts)}"),
            ("돌연변이 전부: 엘리트 부모와 정확히 1요소 상이·풀 내 값·기록 일치",
             bool(muts) and all(mut_ok(v) for v in muts), ""),
            ("엘리트 자손 4개 무변경 보존", len(elite_children) == 4 and elite_preserved,
             f"n={len(elite_children)}"),
            ("구성 합계 = 8 (엘리트+교배+돌연변이)",
             len(elite_children) + len(crosses) + len(muts) == 8, ""),
        ])

        # ---------------- T9 기여도 리포트
        mood_vars = {
            "tournament_id": "t-mood", "title": "무드 기여도 테스트", "generation": 1,
            "seed": 1, "extra_tags": [], "fixed": [],
            "pools": custom["pools"],
            "variants": [mkvar("g1v01", "A", mood="upbeat"), mkvar("g1v02", "B", mood="dreamy"),
                         mkvar("g1v03", "C", mood="calm"), mkvar("g1v04", "D", mood="dark"),
                         mkvar("g1v05", "E", mood="upbeat"), mkvar("g1v06", "F", mood="dreamy"),
                         mkvar("g1v07", "G", mood="calm"), mkvar("g1v08", "H", mood="dark")],
        }
        mood_path = write_json(Path(tmp) / "mood_variants.json", mood_vars)
        mood_of = {v["label"]: v["elements"]["mood"] for v in mood_vars["variants"]}
        strength = {"upbeat": 3, "dreamy": 2, "calm": 1, "dark": 0}
        mood_matches = []
        labs = list("ABCDEFGH")
        for i in range(len(labs)):
            for j in range(i + 1, len(labs)):
                a, b = labs[i], labs[j]
                if strength[mood_of[a]] == strength[mood_of[b]]:
                    w = "draw"
                else:
                    w = a if strength[mood_of[a]] > strength[mood_of[b]] else b
                mood_matches.append({"a": a, "b": b, "winner": w})
        res9 = write_json(Path(tmp) / "res9.json", {"matches": mood_matches})
        report_path = str(Path(tmp) / "report.md")
        rc, so, se = run("report", res9, mood_path, "-o", report_path)
        md = Path(report_path).read_text(encoding="utf-8") if rc == 0 else ""
        rc_j, so_j, _ = run("report", res9, mood_path, "--json")
        try:
            contrib = json.loads(so_j)["contribution"]
            mood_rows = contrib["mood"]
            top_mood = mood_rows[0]
            dark_row = next(r for r in mood_rows if r["value"] == "dark")
        except Exception:
            top_mood, dark_row = {}, {}
        record("T9", "기여도 리포트 생성·요소 판정 정확성", [
            ("종료 0·리포트 파일 생성", rc == 0 and Path(report_path).exists(), f"rc={rc} {se[:80]}"),
            ("순위표·기여도·인사이트 섹션 포함", all(s in md for s in
             ("## Elo 순위표", "## 요소별 기여도", "## 인사이트", "우승 후보")), ""),
            # upbeat 보유 2개 변형: 타 무드 상대 12승 + 동일 무드 맞대결 2무(양쪽 집계)
            # → 승률 (12 + 0.5*2) / 14 = 92.857%. dark는 정반대로 (0 + 1) / 14 = 7.143%.
            ("무드 1위 = upbeat 승률 92.9% (12승 2무 반영)", top_mood.get("value") == "upbeat"
             and abs(top_mood.get("win_rate", -1) - 13 / 14) < 1e-9, str(top_mood)),
            ("dark 승률 7.1% (0승 2무 판정)", abs(dark_row.get("win_rate", -1) - 1 / 14) < 1e-9,
             str(dark_row)),
            ("리포트 표에 upbeat 92.9% 표기", "| upbeat | 92.9% |" in md, ""),
            ("단일값 카테고리(장르) 판정 불가 표기", "기여도 판정 불가" in md, ""),
            ("인사이트에 upbeat 언급", "upbeat" in md.split("## 인사이트")[-1], ""),
        ])

        # ---------------- T10 깨진 입력 처리
        broken = Path(tmp) / "broken.json"
        broken.write_text("{이것은 JSON이 아니다", encoding="utf-8")
        cases = []
        rc_a, _o, se_a = run("variants", str(broken), "-o", str(Path(tmp) / "x.json"))
        cases.append(("깨진 JSON base", rc_a, se_a))
        rc_b, _o, se_b = run("variants", str(Path(tmp) / "nope.json"))
        cases.append(("없는 base 파일", rc_b, se_b))
        empty_base = write_json(Path(tmp) / "empty_base.json", {"elements": {"genre": "k-pop"}})
        rc_c, _o, se_c = run("variants", empty_base)
        cases.append(("요소 부족 base", rc_c, se_c))
        unknown_lab = write_json(Path(tmp) / "res_unknown.json",
                                 {"matches": [{"a": "A", "b": "Z", "winner": "A"}]})
        rc_d, _o, se_d = run("elo", unknown_lab, "--variants", v12_path)
        cases.append(("미지 라벨 대결", rc_d, se_d))
        self_match = write_json(Path(tmp) / "res_self.json",
                                {"matches": [{"a": "A", "b": "A", "winner": "A"}]})
        rc_e, _o, se_e = run("elo", self_match)
        cases.append(("자기 자신과 대결", rc_e, se_e))
        empty_res = write_json(Path(tmp) / "res_empty.json", {"matches": []})
        rc_f, _o, se_f = run("elo", empty_res)
        cases.append(("빈 대결 결과", rc_f, se_f))
        bad_winner = write_json(Path(tmp) / "res_badwin.json",
                                {"matches": [{"a": "A", "b": "B", "winner": "C"}]})
        rc_g, _o, se_g = run("elo", bad_winner)
        cases.append(("잘못된 winner 값", rc_g, se_g))
        rc_h, _o, se_h = run("page", str(broken), "-o", str(Path(tmp) / "x.html"))
        cases.append(("깨진 변형 파일로 page", rc_h, se_h))
        record("T10", "깨진 입력 처리 (전부 종료 2·트레이스백 없음)", [
            (f"{name}: 종료 2·오류 안내·트레이스백 없음",
             rc == 2 and "오류:" in se and "Traceback" not in se, f"rc={rc} se={se.strip()[:80]}")
            for name, rc, se in cases
        ] + [("정상 입력은 여전히 종료 0 (양성 대조)", run("elo", res5)[0] == 0, "")])

    print("=" * 72)
    print("Suno 프롬프트 토너먼트 강화 검수 — 복합 테스트 결과")
    print("=" * 72)
    for var_id, var_name, passed, detail in results:
        print(f"[{'PASS' if passed else 'FAIL'}] {var_id} {var_name}")
        if args.verbose or not passed:
            print(f"       {detail}")
    n_pass = sum(1 for r in results if r[2])
    print("-" * 72)
    print(f"{n_pass}/{len(results)} 변수 통과")
    all_pass = n_pass == len(results)
    print(f"최종 판정: {'PASS — 강화 검수 프로토콜 통과' if all_pass else 'FAIL — 강화 후 전체 재검사 필요'}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
