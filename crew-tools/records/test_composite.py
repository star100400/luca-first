#!/usr/bin/env python3
"""루루 크루 기록·문서부 강화 검수 프로토콜 — 복합 테스트 세트.

consistency_checker.py 와 mission_record.py 각각에 테스트 변수 10가지를 정하고,
(1) 변수별 단독 결함 픽스처, (2) 10가지 결함을 모두 심은 복합 픽스처 한 번의 실행,
(3) 정상 픽스처(오탐 없음) 로 검사한다. 실제 자산은 건드리지 않고 임시 디렉터리에
가짜 명단·시트·이미지·Notion 응답(가짜 notion-cli)을 만들어 검사한다.
실제 Notion 게시는 하지 않는다.

사용법: python3 test_composite.py [--keep]   (종료 코드 0=전 변수 통과, 1=실패)
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
CHECKER = BASE / "consistency_checker.py"
MISSION = BASE / "mission_record.py"
PY = sys.executable

# ---------------------------------------------------------------- 공용 데이터
# (부서, [(이름, 슬러그), ...]) — 실제 roster.md / 이미지 파일명과 동일하게 유지
DEPTS: list[tuple[str, list[tuple[str, str]]]] = [
    ("지휘부", [("루안", "ruan"), ("루카", "luca")]),
    ("정보탐색부", [("테오", "theo"), ("라온", "raon"), ("다온", "daon"), ("세온", "seon"),
                    ("지온", "jion"), ("가온", "gaon"), ("한결", "hangyeol"), ("유나", "yuna"),
                    ("도윤", "doyun"), ("서아", "seoa")]),
    ("코드 작성부", [("미로", "miro"), ("재인", "jaein"), ("시우", "siu"), ("연우", "yeonwoo"),
                     ("하준", "hajun"), ("단우", "danwoo"), ("준서", "junseo"), ("이안", "ian"),
                     ("현우", "hyunwoo"), ("지호", "jiho")]),
    ("디자인·영상부", [("비비", "bibi"), ("루나", "luna"), ("하늘", "haneul"), ("민서", "minseo"),
                       ("지민", "jimin"), ("채원", "chaewon"), ("동현", "donghyun"), ("수아", "sua"),
                       ("건우", "geonwoo"), ("예린", "yerin")]),
    ("기록·문서부", [("해온", "haeon"), ("온유", "onyu"), ("지아", "jia"), ("태민", "taemin"),
                     ("소율", "soyul"), ("다은", "daeun"), ("준혁", "junhyuk"), ("아린", "arin"),
                     ("경민", "gyeongmin"), ("혜원", "hyewon")]),
    ("음악·콘텐츠부", [("리라", "lira"), ("가율", "gayul"), ("선우", "seonwoo"), ("해린", "haerin"),
                       ("정민", "jeongmin"), ("보미", "bomi"), ("시현", "sihyun"), ("나래", "narae"),
                       ("우진", "woojin"), ("다솜", "dasom")]),
    ("운영·지원부", [("소라", "sora"), ("유정", "yujeong"), ("민재", "minjae"), ("서연", "seoyeon"),
                     ("준영", "junyoung"), ("강민", "gangmin"), ("현서", "hyeonseo"), ("도현", "dohyun"),
                     ("나윤", "nayun"), ("재민", "jaemin")]),
]
SLUGS = {name: slug for _, members in DEPTS for name, slug in members}
SHEET_DEPT_LABELS = {  # 시트 파일 -> 소속 부서 목록
    "01-command-info.md": ["지휘부", "정보탐색부"],
    "02-code-beastfolk.md": ["코드 작성부"],
    "03-design-elf.md": ["디자인·영상부"],
    "04-records-sage.md": ["기록·문서부"],
    "05-music-spirit.md": ["음악·콘텐츠부"],
    "06-ops-dwarf.md": ["운영·지원부"],
}
GROUP_PHOTO = {
    "01-command-info.md": "dept-info-group-photo.webp",
    "02-code-beastfolk.md": "dept-code-group-photo.webp",
    "03-design-elf.md": "dept-design-group-photo.webp",
    "04-records-sage.md": "dept-records-group-photo.webp",
    "05-music-spirit.md": "dept-music-group-photo.webp",
    "06-ops-dwarf.md": "dept-ops-group-photo.webp",
}


def load_checker_module():
    spec = importlib.util.spec_from_file_location("consistency_checker", CHECKER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CHECKER_MOD = load_checker_module()
NOTION_PAGES = CHECKER_MOD.NOTION_PAGES  # [(라벨, 페이지ID, 시트파일), ...]


def webp_bytes(index: int) -> bytes:
    """인덱스마다 다른 내용(해시)의 유효한 작은 WEBP."""
    from PIL import Image
    color = ((index * 37) % 256, (index * 91 + 40) % 256, (index * 53 + 80) % 256)
    im = Image.new("RGB", (16, 16), color)
    buf = io.BytesIO()
    im.save(buf, format="WEBP", lossless=True)
    return buf.getvalue()


def run(cmd: list[str], env_extra: dict | None = None) -> subprocess.CompletedProcess:
    import os
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120, env=env)


# ================================================================ consistency_checker
CHECKER_VARS = {
    "C1": "모델시트 이미지 파일 누락 (theo 1장 삭제)",
    "C2": "깨진 이미지 (luna 잘린 WEBP)",
    "C3": "캐릭터 시트 섹션 누락 (서아 섹션 삭제)",
    "C4": "시트 이름 불일치 (유나→유령, 개수 유지)",
    "C5": "roster 인원 누락 (운영·지원부 재민 삭제)",
    "C6": "부서 소속 뒤바뀜 (테오↔미로 시트 교환, 개수·총합 유지)",
    "C7": "이미지 파일명-캐릭터 대응 불일치 (raon→ghost 교체, 개수 유지)",
    "C8": "이미지 내용 중복 (daon 파일에 gaon 이미지 복사)",
    "C9": "Notion 모델시트 이미지 수 불일치 (4차 페이지 jia 이미지 누락)",
    "C10": "시트 섹션 본문 필수 항목 누락 (도윤 제목만 존재)",
}


def build_checker_fixture(root: Path, mutations: set[str]) -> dict:
    """가짜 명단·시트·이미지·Notion 픽스처를 만든다. 결함은 명단/시트/이미지/Notion에 일관되게 심는다."""
    root.mkdir(parents=True, exist_ok=True)
    roster_depts = {dept: [n for n, _ in members] for dept, members in DEPTS}
    # 시트 섹션 모델: {파일: [{name, dept(소속 표기), body}]}
    sheets: dict[str, list[dict]] = {}
    for fname, labels in SHEET_DEPT_LABELS.items():
        secs = []
        for dept in labels:
            for name, _ in dict(DEPTS)[dept]:
                secs.append({"name": name, "dept": dept, "body": True})
        sheets[fname] = secs
    images: dict[str, bytes] = {}
    for i, (name, slug) in enumerate(sorted(SLUGS.items(), key=lambda kv: kv[1])):
        images[f"{slug}-model-sheet.webp"] = webp_bytes(i + 1)
    slug_override: dict[str, str] = {}
    notion_omit: dict[str, set[str]] = {}

    if "C5" in mutations:
        roster_depts["운영·지원부"].remove("재민")
    if "C3" in mutations:
        sheets["01-command-info.md"] = [s for s in sheets["01-command-info.md"] if s["name"] != "서아"]
    if "C4" in mutations:
        for s in sheets["01-command-info.md"]:
            if s["name"] == "유나":
                s["name"] = "유령"
    if "C6" in mutations:
        s01 = sheets["01-command-info.md"]
        s02 = sheets["02-code-beastfolk.md"]
        i = next(i for i, s in enumerate(s01) if s["name"] == "테오")
        j = next(i for i, s in enumerate(s02) if s["name"] == "미로")
        s01[i], s02[j] = s02[j], s01[i]
    if "C10" in mutations:
        for s in sheets["01-command-info.md"]:
            if s["name"] == "도윤":
                s["body"] = False
    if "C1" in mutations:
        images.pop("theo-model-sheet.webp")
    if "C2" in mutations:
        data = images["luna-model-sheet.webp"]
        images["luna-model-sheet.webp"] = data[: len(data) // 2]
    if "C7" in mutations:
        slug_override["라온"] = "ghost"
        images["ghost-model-sheet.webp"] = images.pop("raon-model-sheet.webp")
    if "C8" in mutations:
        images["daon-model-sheet.webp"] = images["gaon-model-sheet.webp"]
    if "C9" in mutations:
        notion_omit["04-records-sage.md"] = {"jia-model-sheet.webp"}

    # --- roster.md
    lines = ["# 테스트 명단", "", "## 부서 구성", ""]
    for dept, _ in DEPTS:
        if dept == "지휘부":
            continue  # 파서가 루안·루카를 고정으로 넣는다
        lines.append(f"### {dept} (10명, 확정)")
        lines.append("")
        for name in roster_depts[dept]:
            lines.append(f"- {name} — 역할")
        lines.append("")
    roster_path = root / "roster.md"
    roster_path.write_text("\n".join(lines), encoding="utf-8")

    # --- 캐릭터 시트
    sheets_dir = root / "characters"
    sheets_dir.mkdir(parents=True, exist_ok=True)
    for fname, secs in sheets.items():
        out = [f"# 테스트 시트 {fname}", "", "## 테스트 가이드", "", "- 안내 문구", ""]
        for s in secs:
            out.append(f"## {s['name']} (テスト)")
            if s["body"]:
                out += [
                    f"- 소속: {s['dept']} / 역할",
                    "- 이세계 클래스: 테스트 클래스",
                    "- 외형: 외형 설명",
                    "- 성격: 성격 설명",
                    "- 말투: 말투 설명",
                    "- 특기 스킬: 스킬 설명",
                    "- 이미지 프롬프트: test prompt",
                ]
            out.append("")
        (sheets_dir / fname).write_text("\n".join(out), encoding="utf-8")

    # --- 이미지
    images_dir = sheets_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    for fname, data in images.items():
        (images_dir / fname).write_bytes(data)
    for k, gp in enumerate(GROUP_PHOTO.values()):
        (images_dir / gp).write_bytes(webp_bytes(500 + k))

    # --- Notion 픽스처 (시트/이미지 상태를 그대로 반영 + C9만 의도적 누락)
    notion_dir = root / "notion"
    notion_dir.mkdir(parents=True, exist_ok=True)
    for label, page_id, sheet_file in NOTION_PAGES:
        page_lines = [f"# 테스트 페이지 {label}", ""]
        for s in sheets[sheet_file]:
            page_lines.append(f"## {s['name']} (テスト)")
            slug = slug_override.get(s["name"], SLUGS.get(s["name"]))
            if slug:
                fname = f"{slug}-model-sheet.webp"
                if fname in images and fname not in notion_omit.get(sheet_file, set()):
                    page_lines.append(f"name={fname}")
            page_lines.append("")
        page_lines.append(f"name={GROUP_PHOTO[sheet_file]}")
        (notion_dir / f"{page_id}.txt").write_text("\n".join(page_lines), encoding="utf-8")

    return {"roster": roster_path, "sheets_dir": sheets_dir,
            "images_dir": images_dir, "notion_dir": notion_dir}


FAKE_CLI_SRC = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
payload = json.loads(args[args.index("--arguments-json") + 1])
page_id = payload["id"]
text = (Path(os.environ["FAKE_NOTION_DIR"]) / f"{page_id}.txt").read_text(encoding="utf-8")
print(json.dumps({"result": {"content": [{"text": json.dumps({"text": text})}]}}))
'''


def run_checker(fixture: dict, fake_cli: Path, tag: str, work: Path) -> tuple[int, list[str], str]:
    out_md = work / f"checker-{tag}.md"
    out_json = work / f"checker-{tag}.json"
    proc = run([PY, str(CHECKER),
                "--roster", str(fixture["roster"]),
                "--sheets-dir", str(fixture["sheets_dir"]),
                "--images-dir", str(fixture["images_dir"]),
                "--notion-cli", str(fake_cli),
                "--out", str(out_md), "--json-out", str(out_json), "--quiet"],
               env_extra={"FAKE_NOTION_DIR": str(fixture["notion_dir"])})
    problems: list[str] = []
    if out_json.exists():
        problems = json.loads(out_json.read_text(encoding="utf-8")).get("problems", [])
    return proc.returncode, problems, proc.stdout + proc.stderr


def checker_marker(var: str, code: int, problems: list[str]) -> bool:
    text = "\n".join(problems)
    if code != 1:
        return False
    if var == "C1":
        return "theo-model-sheet.webp" in text or ("이미지 파일 수" in text and "61" in text)
    if var == "C2":
        return "luna-model-sheet.webp" in text
    if var == "C3":
        return "서아" in text
    if var == "C4":
        return "유령" in text
    if var == "C5":
        return "재민" in text
    if var == "C6":
        return "소속" in text and ("미로" in text or "테오" in text)
    if var == "C7":
        return "ghost-model-sheet.webp" in text
    if var == "C8":
        return "중복" in text and "daon-model-sheet.webp" in text and "gaon-model-sheet.webp" in text
    if var == "C9":
        return "Notion 4차 모델시트 이미지 수" in text
    if var == "C10":
        return "도윤" in text and "필수 항목" in text
    return False


def test_checker(work: Path) -> dict:
    fake_cli = work / "fake-notion-cli"
    fake_cli.write_text(FAKE_CLI_SRC, encoding="utf-8")
    fake_cli.chmod(0o755)
    results: dict[str, dict] = {}

    # 정상 픽스처 (오탐 없음)
    fx = build_checker_fixture(work / "checker-clean", set())
    code, problems, _ = run_checker(fx, fake_cli, "clean", work)
    results["N0"] = {"pass": code == 0 and not problems, "code": code, "problems": problems}

    # 변수별 단독 결함
    isolated: dict[str, bool] = {}
    for var in CHECKER_VARS:
        fx = build_checker_fixture(work / f"checker-{var}", {var})
        code, problems, _ = run_checker(fx, fake_cli, var, work)
        isolated[var] = checker_marker(var, code, problems)

    # 복합 픽스처: 10가지 결함을 한 번에
    fx = build_checker_fixture(work / "checker-composite", set(CHECKER_VARS))
    code, problems, stdout = run_checker(fx, fake_cli, "composite", work)
    results["composite_code"] = code
    results["composite_problems"] = problems
    results["composite_stdout_tail"] = stdout.strip().splitlines()[-3:]
    for var in CHECKER_VARS:
        comp = checker_marker(var, code, problems)
        results[var] = {"pass": isolated[var] and comp, "isolated": isolated[var], "composite": comp}
    return results


# ================================================================ mission_record
MISSION_VARS = {
    "M1": "중복 임무 ID 재등록 거부",
    "M2": "무효 부서 입력 거부",
    "M3": "무효 날짜 입력 거부",
    "M4": "공백 제목/요약 거부",
    "M5": "초안 파일 삭제 후 check 검출",
    "M6": "초안 내용 훼손 검출 (내용 교체)",
    "M7": "일지 항목 누락 검출 (제목 부분 문자열 함정 포함)",
    "M8": "대장 내 중복 임무 ID 검출",
    "M9": "대장 필드 값 무효 검출 (부서·ID·게시 URL)",
    "M10": "고아 기록 검출 (대장에 없는 초안·일지 항목)",
}
DATE = "2026-12-16"


def mission_create(dirs: dict, title: str, dept: str = "기록·문서부",
                   summary: str = "결과 요약", date: str = DATE) -> subprocess.CompletedProcess:
    return run([PY, str(MISSION), "create", "--title", title, "--dept", dept,
                "--summary", summary, "--date", date,
                "--out-dir", str(dirs["out_dir"]), "--ledger", str(dirs["ledger"]),
                "--log", str(dirs["log"])])


def mission_check(dirs: dict, tag: str, work: Path) -> tuple[int, str]:
    help_out = run([PY, str(MISSION), "check", "--help"]).stdout
    cmd = [PY, str(MISSION), "check", "--ledger", str(dirs["ledger"]),
           "--out", str(work / f"mission-check-{tag}.md")]
    if "--out-dir" in help_out:
        cmd += ["--out-dir", str(dirs["out_dir"])]
    if "--log" in help_out:
        cmd += ["--log", str(dirs["log"])]
    proc = run(cmd)
    return proc.returncode, proc.stdout + proc.stderr


def mission_dirs(root: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    return {"out_dir": root / "missions", "ledger": root / "missions.jsonl",
            "log": root / "adventure_log.md"}


def load_ledger_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]


def write_ledger_rows(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def row_line(text: str, entry_id: str) -> str:
    for line in text.splitlines():
        if entry_id in line and line.startswith("|"):
            return line
    return ""


def build_mission_composite(root: Path) -> dict:
    """정상 임무 1건 + 결함 임무들을 심은 복합 대장/일지/초안을 만든다."""
    dirs = mission_dirs(root)
    ids = {}
    specs = {
        "normal": ("정상 임무 알파", "정상적으로 기록된 임무"),
        "M5": ("초안 삭제 임무", "초안이 지워진 임무"),
        "M6": ("초안 훼손 임무", "초안 내용이 바뀐 임무"),
        "M7": ("검수 대상", "일지 항목이 지워진 임무"),
        "M7b": ("검수 대상 강화", "부분 문자열 함정용 정상 임무"),
        "M8": ("중복 대장 임무", "대장 줄이 복제된 임무"),
        "M9": ("필드 무효 임무", "대장 필드가 무효한 임무"),
    }
    for key, (title, summary) in specs.items():
        proc = mission_create(dirs, title, summary=summary)
        assert proc.returncode == 0, f"픽스처 생성 실패 {key}: {proc.stdout}{proc.stderr}"
        ids[key] = f"{DATE}-{re.sub(r'[^0-9A-Za-z가-힣]+', '-', title).strip('-')}"

    rows = load_ledger_rows(dirs["ledger"])
    by_id = {r["id"]: r for r in rows}

    # M5: 초안 파일 삭제
    Path(by_id[ids["M5"]]["draft_path"]).unlink()
    # M6: 초안 내용 교체
    Path(by_id[ids["M6"]]["draft_path"]).write_text("전혀 다른 내용\n", encoding="utf-8")
    # M7: 일지에서 '검수 대상' 항목 블록만 제거 (제목은 '검수 대상 강화' 제목에 부분 문자열로 남음)
    log_text = dirs["log"].read_text(encoding="utf-8")
    log_text = re.sub(rf"## {DATE} — 검수 대상\n.*?(?=\n## |\Z)", "", log_text, flags=re.S)
    assert "검수 대상" in log_text  # 함정 확인: 부분 문자열은 남아 있다
    # M10(일지): 고아 일지 항목 추가
    log_text += f"## {DATE} — 고아 일지 임무\n\n- 담당 부서: 기록·문서부\n- 결과 요약: 대장에 없는 항목\n"
    dirs["log"].write_text(log_text, encoding="utf-8")
    # M8: 대장 줄 복제
    rows.append(dict(by_id[ids["M8"]]))
    # M9: 대장 필드 무효화
    for r in rows:
        if r["id"] == ids["M9"]:
            r["id"] = f"{DATE}-다른아이디"
            r["dept"] = "없는부서"
            r["status"] = "posted"
            r["notion_url"] = "not-a-url"
    write_ledger_rows(dirs["ledger"], rows)
    ids["M9"] = f"{DATE}-다른아이디"
    # M10(초안): 고아 초안 파일 추가
    orphan = dirs["out_dir"] / f"{DATE}-고아-임무-meeting-draft.md"
    orphan.write_text("# 회의록 초안 — 고아 임무\n", encoding="utf-8")
    return {"dirs": dirs, "ids": ids, "orphan_draft": orphan.name}


def test_mission(work: Path) -> dict:
    results: dict[str, dict] = {}

    # N0: 정상 생성·점검 (오탐 없음)
    dirs = mission_dirs(work / "mission-clean")
    ok = True
    for title in ("정상 임무 하나", "정상 임무 둘"):
        ok = ok and mission_create(dirs, title).returncode == 0
    code, text = mission_check(dirs, "clean", work)
    results["N0"] = {"pass": ok and code == 0 and "기록 누락 없음" in text, "code": code}

    # 복합 픽스처: check 한 번으로 M5~M10 전부 검출
    comp = build_mission_composite(work / "mission-composite")
    dirs, ids = comp["dirs"], comp["ids"]
    code, text = mission_check(dirs, "composite", work)
    results["composite_code"] = code
    results["composite_tail"] = text.strip().splitlines()[-3:]
    results["M5"] = {"pass": code == 1 and "초안 파일 없음" in row_line(text, ids["M5"])}
    results["M6"] = {"pass": code == 1 and "초안 내용" in row_line(text, ids["M6"])}
    results["M7"] = {"pass": code == 1 and "일지에 해당 임무 항목 없음" in row_line(text, ids["M7"])}
    # 제목 자체에 '중복/무효'가 들어 있어, 상태 문구(중복 임무 ID / 값 무효·형식 무효)로 판정한다
    results["M8"] = {"pass": code == 1 and "중복 임무 ID" in row_line(text, ids["M8"])}
    m9_line = row_line(text, ids["M9"])
    results["M9"] = {"pass": code == 1 and ("값 무효" in m9_line or "형식 무효" in m9_line)}
    results["M10"] = {"pass": code == 1 and "고아" in text
                      and comp["orphan_draft"] in text and "고아 일지 임무" in text}
    # 복합 픽스처 안의 정상 임무 오탐 없음
    normal_line = row_line(text, ids["normal"])
    trap_line = row_line(text, ids["M7b"])
    results["composite_no_false_positive"] = {
        "pass": bool(normal_line) and "누락" not in normal_line
                and bool(trap_line) and "누락" not in trap_line}

    # create 측 변수 (각각 새 디렉터리에서, 거부 시 흔적이 남지 않는지까지 확인)
    def fresh(tag: str) -> dict:
        return mission_dirs(work / f"mission-{tag}")

    d = fresh("M1")
    first = mission_create(d, "중복 등록 임무").returncode
    before = d["ledger"].read_text(encoding="utf-8") if d["ledger"].exists() else ""
    second = mission_create(d, "중복 등록 임무")
    after = d["ledger"].read_text(encoding="utf-8") if d["ledger"].exists() else ""
    results["M1"] = {"pass": first == 0 and second.returncode == 2 and before == after}

    d = fresh("M2")
    p = mission_create(d, "부서 무효 임무", dept="없는부서")
    results["M2"] = {"pass": p.returncode == 2 and not d["ledger"].exists()}

    d = fresh("M3")
    p = mission_create(d, "날짜 무효 임무", date="2026-13-40")
    results["M3"] = {"pass": p.returncode == 2 and not d["ledger"].exists()}

    d = fresh("M4a")
    p1 = mission_create(d, "   ", summary="요약")
    d = fresh("M4b")
    p2 = mission_create(d, "요약 공백 임무", summary="  ")
    results["M4"] = {"pass": p1.returncode == 2 and p2.returncode == 2
                     and not (work / "mission-M4a" / "missions.jsonl").exists()
                     and not (work / "mission-M4b" / "missions.jsonl").exists()}
    return results


# ================================================================ 보너스 검사
def test_bonus(work: Path) -> dict:
    bonus: dict[str, bool] = {}
    # checker --notion-fixture-dir 옵션 (가짜 CLI 없이 픽스처 디렉터리로 대조)
    fx = build_checker_fixture(work / "bonus-fixture-dir", set())
    help_out = run([PY, str(CHECKER), "--help"]).stdout
    if "--notion-fixture-dir" in help_out:
        proc = run([PY, str(CHECKER), "--roster", str(fx["roster"]),
                    "--sheets-dir", str(fx["sheets_dir"]), "--images-dir", str(fx["images_dir"]),
                    "--notion-fixture-dir", str(fx["notion_dir"]),
                    "--out", str(work / "bonus-fixture.md"), "--quiet"])
        bonus["checker --notion-fixture-dir 정상 통과"] = proc.returncode == 0
    else:
        bonus["checker --notion-fixture-dir 정상 통과"] = False
    # checker 입력 경로 없음 -> 종료 코드 2
    proc = run([PY, str(CHECKER), "--roster", str(work / "no-such.md"), "--quiet"])
    bonus["checker 입력 경로 없음 종료코드 2"] = proc.returncode == 2
    # mission 깨진 대장 (JSON 객체 아닌 행) -> 크래시 없이 종료 코드 2
    dirs = mission_dirs(work / "bonus-broken-ledger")
    dirs["ledger"].write_text("[]\n", encoding="utf-8")
    code, text = mission_check(dirs, "bonus", work)
    bonus["mission 깨진 대장 행 종료코드 2 (크래시 아님)"] = code == 2 and "Traceback" not in text
    # mission 깨진 JSON 문법 -> 종료 코드 2
    dirs = mission_dirs(work / "bonus-broken-json")
    dirs["ledger"].write_text("{깨진 json\n", encoding="utf-8")
    code, text = mission_check(dirs, "bonus2", work)
    bonus["mission 깨진 JSON 대장 종료코드 2"] = code == 2 and "Traceback" not in text
    return bonus


# ================================================================ 실행
def main() -> int:
    ap = argparse.ArgumentParser(description="기록·문서부 강화 검수 복합 테스트")
    ap.add_argument("--keep", action="store_true", help="임시 작업 디렉터리를 지우지 않는다 (기본값도 유지)")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="records-composite-"))
    print(f"작업 디렉터리: {work}")

    checker = test_checker(work)
    print("\n== consistency_checker.py ==")
    print(f"N0 정상 상태 통과(오탐 없음): {'PASS' if checker['N0']['pass'] else 'FAIL'} "
          f"(종료코드 {checker['N0']['code']}, 문제 {len(checker['N0']['problems'])}건)")
    all_pass = checker["N0"]["pass"]
    for var, desc in CHECKER_VARS.items():
        r = checker[var]
        all_pass = all_pass and r["pass"]
        print(f"{var} {desc}: {'PASS' if r['pass'] else 'FAIL'} "
              f"(단독 {'검출' if r['isolated'] else '놓침'} / 복합 {'검출' if r['composite'] else '놓침'})")
    print(f"복합 실행 종료코드: {checker['composite_code']}, 문제 {len(checker['composite_problems'])}건")
    for p in checker["composite_problems"]:
        print(f"  - {p}")

    mission = test_mission(work)
    print("\n== mission_record.py ==")
    print(f"N0 정상 생성·점검 통과(오탐 없음): {'PASS' if mission['N0']['pass'] else 'FAIL'}")
    all_pass = all_pass and mission["N0"]["pass"] and mission["composite_no_false_positive"]["pass"]
    for var, desc in MISSION_VARS.items():
        r = mission[var]
        all_pass = all_pass and r["pass"]
        print(f"{var} {desc}: {'PASS' if r['pass'] else 'FAIL'}")
    print(f"복합 check 종료코드: {mission['composite_code']}, "
          f"정상 임무 오탐 없음: {'PASS' if mission['composite_no_false_positive']['pass'] else 'FAIL'}")
    for line in mission["composite_tail"]:
        print(f"  {line}")

    bonus = test_bonus(work)
    print("\n== 보너스 검사 ==")
    for name, ok in bonus.items():
        print(f"{name}: {'PASS' if ok else 'FAIL'}")

    print(f"\n최종 판정: {'전 변수 통과 (PASS)' if all_pass else '실패 (FAIL) — 강화 후 재검사 필요'}")
    print(f"작업 디렉터리 유지: {work}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
