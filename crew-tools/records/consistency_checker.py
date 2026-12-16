#!/usr/bin/env python3
"""루루 크루 기록 일관성 검수 게이트 (기록·문서부).

roster.md 명단(62명), 캐릭터 시트 파일 섹션(소속 부서·본문 필수 항목 포함),
모델 시트 이미지(파일명↔이름 대응·내용 중복 포함),
Notion 캐릭터 페이지 6개의 이미지/섹션을 대조해 표 형태 리포트를 만든다.

종료 코드: 0=통과, 1=불일치(검수 실패), 2=실행 오류(입력 없음/파싱 불가 등).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
DEFAULT_ROSTER = HOME / "workspace/party/roster.md"
DEFAULT_SHEETS_DIR = HOME / "workspace/party/characters"
DEFAULT_IMAGES_DIR = HOME / "workspace/party/characters/images"
DEFAULT_NOTION_CLI = "/opt/hatch/bin/notion-cli"
DEFAULT_OUT = Path(__file__).resolve().parent / "output" / "consistency_report.md"

# 시트 파일 -> (표시 이름, 기대 인원). 01은 지휘부 2 + 정보탐색부 10 = 12.
SHEET_FILES = [
    ("01-command-info.md", "지휘부·정보탐색부", 12),
    ("02-code-beastfolk.md", "코드 작성부", 10),
    ("03-design-elf.md", "디자인·영상부", 10),
    ("04-records-sage.md", "기록·문서부", 10),
    ("05-music-spirit.md", "음악·콘텐츠부", 10),
    ("06-ops-dwarf.md", "운영·지원부", 10),
]

NOTION_PAGES = [
    ("1차", "438229e1-2e6b-8154-9042-cef3e4f5aadc", "01-command-info.md"),
    ("2차", "438229e1-2e6b-8116-aa25-e4cb73535155", "02-code-beastfolk.md"),
    ("3차", "438229e1-2e6b-815f-b4e1-c17665b01f8b", "03-design-elf.md"),
    ("4차", "438229e1-2e6b-810d-bb15-c49a32dc6342", "04-records-sage.md"),
    ("5차", "438229e1-2e6b-8177-a96e-d12a37fb5ded", "05-music-spirit.md"),
    ("6차", "438229e1-2e6b-8147-b578-c7ccff09f1ce", "06-ops-dwarf.md"),
]

GUIDE_HINTS = ("가이드", "공통 스타일")

# 시트 파일 -> 소속 부서 (roster 부서명). 파일 안 캐릭터가 이 부서 소속이어야 한다.
SHEET_DEPTS = {
    "01-command-info.md": ["지휘부", "정보탐색부"],
    "02-code-beastfolk.md": ["코드 작성부"],
    "03-design-elf.md": ["디자인·영상부"],
    "04-records-sage.md": ["기록·문서부"],
    "05-music-spirit.md": ["음악·콘텐츠부"],
    "06-ops-dwarf.md": ["운영·지원부"],
}
EXPECTED_DEPTS = ["지휘부", "정보탐색부", "코드 작성부", "디자인·영상부",
                  "기록·문서부", "음악·콘텐츠부", "운영·지원부"]

# 캐릭터 섹션 본문의 필수 항목 (실제 시트 62개 섹션 공통 항목)
REQUIRED_SECTION_KEYS = ["소속", "이세계 클래스", "외형", "성격", "말투", "특기 스킬", "이미지 프롬프트"]

# 이름 -> 모델시트 파일 슬러그 (<슬러그>-model-sheet.webp). 실제 이미지 파일명과 동일.
NAME_SLUGS = {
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


def parse_roster(path: Path) -> dict[str, list[str]]:
    """roster.md의 부서 구성 섹션에서 부서별 명단을 뽑는다. 지휘부(루안·루카) 포함."""
    text = path.read_text(encoding="utf-8")
    depts: dict[str, list[str]] = {"지휘부": ["루안", "루카"]}
    current: str | None = None
    for line in text.splitlines():
        m = re.match(r"^###\s+(.+?부)\s*\(10명", line)
        if m:
            current = m.group(1).strip()
            depts.setdefault(current, [])
            continue
        if line.startswith("## ") or line.startswith("### "):
            if current and not line.startswith("### "):
                current = None
            elif line.startswith("### ") and not m:
                # 부서 하위 팀 제목(수집팀 등)은 '###'가 아니라 일반 텍스트이므로,
                # 다른 ### 섹션이 오면 부서 수집을 멈춘다.
                current = None
            continue
        if current:
            m2 = re.match(r"^-\s+([가-힣]+)\s+—", line)
            if m2:
                depts[current].append(m2.group(1))
    return depts


def parse_sheet_sections(path: Path) -> tuple[list[dict], list[str]]:
    """캐릭터 시트를 섹션 단위로 파싱한다.

    반환: (섹션 목록[{name, fields{항목: 값}}], 형식 위반 제목 목록).
    가이드 제목은 건너뛰고, '## 이름 (가타카나)' 형식이 아닌 ## 제목은 형식 위반으로 모은다.
    """
    sections: list[dict] = []
    malformed: list[str] = []
    current: dict | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            if any(h in heading for h in GUIDE_HINTS):
                current = None
                continue
            m = re.match(r"^([가-힣]+)\s*\(", heading)
            if m:
                current = {"name": m.group(1), "fields": {}}
                sections.append(current)
            else:
                malformed.append(heading)
                current = None
            continue
        if current is not None:
            fm = re.match(r"^-\s+([^:：]+)[:：]\s*(.*)$", line)
            if fm:
                current["fields"][fm.group(1).strip()] = fm.group(2).strip()
    return sections, malformed


def parse_sheet_characters(path: Path) -> list[str]:
    """캐릭터 시트에서 '## 이름 (가타카나)' 섹션의 한국어 이름 목록을 뽑는다."""
    sections, _ = parse_sheet_sections(path)
    return [s["name"] for s in sections]


def list_model_sheets(images_dir: Path) -> list[Path]:
    return sorted(p for p in images_dir.glob("*-model-sheet.webp"))


def validate_images(paths: list[Path]) -> list[str]:
    """Pillow가 있으면 WEBP로 끝까지 디코딩되는지, 아니면 크기>0인지 검사. 문제 목록 반환."""
    problems: list[str] = []
    try:
        from PIL import Image
        have_pil = True
    except Exception:
        have_pil = False
    for p in paths:
        if p.stat().st_size <= 0:
            problems.append(f"{p.name}: 파일 크기 0")
            continue
        if have_pil:
            try:
                with Image.open(p) as im:
                    im.verify()
                with Image.open(p) as im:
                    if (im.format or "").upper() != "WEBP":
                        problems.append(f"{p.name}: 형식이 WEBP가 아님({im.format})")
                        continue
                    im.load()  # verify를 통과해도 본문이 잘린 경우를 잡는다
                    if im.size[0] <= 0 or im.size[1] <= 0:
                        problems.append(f"{p.name}: 이미지 크기 이상({im.size})")
            except Exception as e:
                problems.append(f"{p.name}: 이미지 열기 실패({e})")
    return problems


def image_hash_duplicates(paths: list[Path]) -> list[list[str]]:
    """내용(SHA256)이 같은 모델시트 파일 그룹 목록. 다른 캐릭터 이미지를 복사한 경우를 잡는다."""
    by_hash: dict[str, list[str]] = {}
    for p in paths:
        try:
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            continue
        by_hash.setdefault(digest, []).append(p.name)
    return [sorted(names) for names in by_hash.values() if len(names) > 1]


def notion_fetch_text(notion_cli: str, page_id: str, fixture_dir: Path | None = None) -> str:
    """notion-cli fetch 결과에서 페이지 본문 text를 꺼낸다.

    fixture_dir가 있으면 네트워크 대신 <fixture_dir>/<페이지ID>.txt 를 읽는다(오프라인 검수·테스트용).
    """
    if fixture_dir is not None:
        fpath = fixture_dir / f"{page_id}.txt"
        if not fpath.exists():
            raise RuntimeError(f"Notion 픽스처 파일 없음: {fpath}")
        return fpath.read_text(encoding="utf-8")
    proc = subprocess.run(
        [notion_cli, "call-tool", "--name", "notion-fetch",
         "--arguments-json", json.dumps({"id": page_id})],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"notion-cli 종료 코드 {proc.returncode}: {proc.stderr.strip()[:300]}")
    data = json.loads(proc.stdout)
    content = None
    if isinstance(data.get("result"), dict):
        content = data["result"].get("content")
    if not content:
        content = data.get("content")
    if not content:
        raise RuntimeError("notion-fetch 결과에 content가 없음")
    inner = json.loads(content[0]["text"])
    return inner.get("text", "")


def parse_notion_page(text: str) -> tuple[list[str], list[str], list[str]]:
    """(캐릭터 이름, 모델시트 이미지 파일명, 그 외 이미지 파일명).

    Notion 페이지에는 캐릭터 모델시트 외에 부서 단체사진(dept-*-group-photo.webp)이
    1장씩 들어 있으므로 둘을 구분해 센다.
    """
    names = re.findall(r"^##\s+([가-힣]+)\s*\(", text, flags=re.M)
    images = re.findall(r'name=([A-Za-z0-9_\-]+\.webp)', text)
    model = [i for i in images if i.endswith("-model-sheet.webp")]
    other = [i for i in images if not i.endswith("-model-sheet.webp")]
    return names, model, other


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="루루 크루 기록 일관성 검수 게이트")
    ap.add_argument("--roster", type=Path, default=DEFAULT_ROSTER)
    ap.add_argument("--sheets-dir", type=Path, default=DEFAULT_SHEETS_DIR)
    ap.add_argument("--images-dir", type=Path, default=DEFAULT_IMAGES_DIR)
    ap.add_argument("--expected-total", type=int, default=62)
    ap.add_argument("--notion-cli", default=DEFAULT_NOTION_CLI)
    ap.add_argument("--notion-fixture-dir", type=Path, default=None,
                    help="Notion 페이지 본문을 <디렉터리>/<페이지ID>.txt 파일로 대신 읽는다(오프라인 검수·테스트)")
    ap.add_argument("--no-notion", action="store_true", help="Notion 대조를 건너뛴다(행은 SKIP)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="마크다운 리포트 경로")
    ap.add_argument("--json-out", type=Path, default=None, help="JSON 리포트 경로(선택)")
    ap.add_argument("--quiet", action="store_true", help="표준 출력에 리포트를 찍지 않는다")
    args = ap.parse_args(argv)

    for p, label in [(args.roster, "roster"), (args.sheets_dir, "sheets-dir"), (args.images_dir, "images-dir")]:
        if not p.exists():
            print(f"오류: {label} 경로가 없음: {p}", file=sys.stderr)
            return 2

    rows: list[dict] = []      # {item, expected, actual, verdict, note}
    problems: list[str] = []

    def add(item, expected, actual, ok, note=""):
        rows.append({"item": item, "expected": str(expected), "actual": str(actual),
                     "verdict": "통과" if ok else "실패", "note": note})
        if not ok:
            problems.append(f"{item}: 기대 {expected} / 실제 {actual} {note}".strip())

    # 1) roster 명단
    depts = parse_roster(args.roster)
    roster_names: list[str] = []
    dept_rows = []
    for dept in EXPECTED_DEPTS:
        members = depts.get(dept)
        if members is None:
            add(f"roster 부서 섹션 · {dept}", "존재", "없음 (제목 파싱 실패)", False)
            members = []
        roster_names.extend(members)
        exp = 2 if dept == "지휘부" else 10
        dept_rows.append((dept, exp, len(members), members))
        add(f"roster 명단 · {dept}", exp, len(members), len(members) == exp)
    for dept in depts:
        if dept not in EXPECTED_DEPTS:
            add(f"roster 알 수 없는 부서 · {dept}", "없음", "있음", False)
    add("roster 전체 인원", args.expected_total, len(roster_names),
        len(roster_names) == args.expected_total)
    dup = [n for n, c in Counter(roster_names).items() if c > 1]
    add("roster 중복 이름", "없음", ", ".join(dup) if dup else "없음", not dup)

    # 2) 캐릭터 시트 섹션
    sheet_names_all: list[str] = []
    sheet_by_file: dict[str, list[str]] = {}
    body_problems: list[str] = []
    for fname, label, exp in SHEET_FILES:
        fpath = args.sheets_dir / fname
        if not fpath.exists():
            add(f"캐릭터 시트 · {fname}", "파일 존재", "없음", False)
            sheet_by_file[fname] = []
            continue
        sections, malformed = parse_sheet_sections(fpath)
        names = [s["name"] for s in sections]
        sheet_by_file[fname] = names
        sheet_names_all.extend(names)
        add(f"캐릭터 시트 섹션 · {label} ({fname})", exp, len(names), len(names) == exp)
        # 소속 부서 일치: 이 파일의 캐릭터는 roster의 해당 부서 명단과 정확히 같아야 한다
        expected_names: set[str] = set()
        for dept in SHEET_DEPTS[fname]:
            expected_names.update(depts.get(dept, []))
        wrong_dept = sorted(set(names) - expected_names)
        absent = sorted(expected_names - set(names))
        dept_note = []
        if wrong_dept:
            dept_note.append(f"부서 외 이름: {', '.join(wrong_dept)}")
        if absent:
            dept_note.append(f"빠진 이름: {', '.join(absent)}")
        add(f"시트 소속 부서 일치 · {label} ({fname})", "일치",
            "일치" if not dept_note else "; ".join(dept_note), not dept_note)
        # 섹션 본문 필수 항목 + 소속 표기 + 제목 형식
        for h in malformed:
            body_problems.append(f"{fname}: 형식 위반 섹션 제목 '{h}'")
        for s in sections:
            missing_keys = [k for k in REQUIRED_SECTION_KEYS if not s["fields"].get(k)]
            if missing_keys:
                body_problems.append(f"{fname}:{s['name']} 필수 항목 누락({', '.join(missing_keys)})")
            affiliation = s["fields"].get("소속", "")
            if affiliation and not any(d in affiliation for d in SHEET_DEPTS[fname]):
                body_problems.append(f"{fname}:{s['name']} 소속 부서 불일치({affiliation})")
    add("캐릭터 시트 전체 섹션", args.expected_total, len(sheet_names_all),
        len(sheet_names_all) == args.expected_total)
    sheet_dup = [n for n, c in Counter(sheet_names_all).items() if c > 1]
    add("시트 중복 이름", "없음", ", ".join(sheet_dup) if sheet_dup else "없음", not sheet_dup)
    add("캐릭터 시트 섹션 본문 필수 항목", "전부 완비",
        "전부 완비" if not body_problems else f"{len(body_problems)}건 문제",
        not body_problems, "; ".join(body_problems))

    roster_set, sheet_set = set(roster_names), set(sheet_names_all)
    missing_in_sheets = sorted(roster_set - sheet_set)
    extra_in_sheets = sorted(sheet_set - roster_set)
    add("시트에 빠진 명단 이름", "없음", ", ".join(missing_in_sheets) if missing_in_sheets else "없음",
        not missing_in_sheets)
    add("명단에 없는 시트 이름", "없음", ", ".join(extra_in_sheets) if extra_in_sheets else "없음",
        not extra_in_sheets)

    # 3) 모델 시트 이미지
    images = list_model_sheets(args.images_dir)
    image_names = [p.name for p in images]
    add("모델 시트 이미지 파일 수 (*-model-sheet.webp)", args.expected_total, len(images),
        len(images) == args.expected_total)
    img_problems = validate_images(images)
    add("모델 시트 이미지 무결성 (WEBP 열기)", "전부 정상",
        "전부 정상" if not img_problems else f"{len(img_problems)}건 문제", not img_problems,
        "; ".join(img_problems[:5]))
    # 파일명 ↔ 명단 이름 대응: 개수만 맞고 엉뚱한 파일이 섞인 경우를 잡는다
    expected_files: dict[str, str] = {}
    slug_missing_names: list[str] = []
    for n in roster_names:
        slug = NAME_SLUGS.get(n)
        if slug:
            expected_files[f"{slug}-model-sheet.webp"] = n
        else:
            slug_missing_names.append(n)
    missing_files = sorted(set(expected_files) - set(image_names))
    unknown_files = sorted(set(image_names) - set(expected_files))
    slug_note = []
    if missing_files:
        slug_note.append(f"누락 파일: {', '.join(missing_files)}")
    if slug_missing_names:
        slug_note.append(f"슬러그 표에 없는 이름: {', '.join(slug_missing_names)}")
    add("모델시트 파일명 대응 · 명단 이름의 파일 누락", "없음",
        "없음" if not slug_note else "; ".join(slug_note), not slug_note)
    add("모델시트 파일명 대응 · 명단에 없는 파일", "없음",
        ", ".join(unknown_files) if unknown_files else "없음", not unknown_files)
    dup_groups = image_hash_duplicates(images)
    add("모델 시트 이미지 내용 중복 (SHA256)", "없음",
        "없음" if not dup_groups else f"{len(dup_groups)}개 그룹", not dup_groups,
        "; ".join(" = ".join(g) for g in dup_groups))

    # 4) Notion 페이지 6개
    notion_detail = []
    if args.no_notion:
        rows.append({"item": "Notion 페이지 대조", "expected": "6개 페이지",
                     "actual": "건너뜀(--no-notion)", "verdict": "SKIP", "note": ""})
    else:
        total_notion_images = 0
        notion_image_files: list[str] = []
        notion_other_files: list[str] = []
        for label, page_id, sheet_file in NOTION_PAGES:
            exp = dict((f, e) for f, _, e in SHEET_FILES)[sheet_file]
            try:
                text = notion_fetch_text(args.notion_cli, page_id, args.notion_fixture_dir)
            except Exception as e:
                add(f"Notion {label} fetch", "성공", f"실패: {e}", False)
                notion_detail.append((label, page_id, None, None))
                continue
            names, imgs, others = parse_notion_page(text)
            total_notion_images += len(imgs)
            notion_image_files.extend(imgs)
            notion_other_files.extend(others)
            notion_detail.append((label, page_id, names, imgs))
            add(f"Notion {label} 캐릭터 섹션 수", exp, len(names), len(names) == exp)
            add(f"Notion {label} 모델시트 이미지 수", exp, len(imgs), len(imgs) == exp)
            add(f"Notion {label} 단체사진 등 기타 이미지 수", 1, len(others), len(others) == 1,
                ", ".join(others))
            sheet_names = sheet_by_file.get(sheet_file, [])
            same_names = names == sheet_names
            add(f"Notion {label} 이름 순서 = 시트 파일", "일치",
                "일치" if same_names else f"다름 (Notion {names} vs 시트 {sheet_names})", same_names)
        add("Notion 전체 모델시트 이미지 수", args.expected_total, total_notion_images,
            total_notion_images == args.expected_total)
        local_set = set(image_names)
        notion_set = set(notion_image_files)
        only_notion = sorted(notion_set - local_set)
        only_local = sorted(local_set - notion_set)
        add("Notion에만 있는 모델시트 파일", "없음", ", ".join(only_notion) if only_notion else "없음",
            not only_notion)
        add("로컬에만 있는 모델시트 파일", "없음", ", ".join(only_local) if only_local else "없음",
            not only_local)
        local_all = {p.name for p in args.images_dir.glob("*.webp")}
        missing_others = sorted(set(notion_other_files) - local_all)
        add("Notion 기타 이미지의 로컬 원본 존재", "전부 존재",
            "전부 존재" if not missing_others else ", ".join(missing_others), not missing_others)

    passed = not problems
    now = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M %Z")

    lines = []
    lines.append("# 루루 크루 기록 일관성 검수 리포트")
    lines.append("")
    lines.append(f"- 실행 시각: {now}")
    lines.append(f"- 최종 판정: **{'통과 (PASS)' if passed else '실패 (FAIL)'}**")
    lines.append(f"- roster: `{args.roster}`")
    lines.append(f"- 캐릭터 시트: `{args.sheets_dir}` / 이미지: `{args.images_dir}`")
    lines.append("")
    lines.append("| 항목 | 기대 | 실제 | 판정 | 비고 |")
    lines.append("|---|---|---|---|---|")
    for r in rows:
        lines.append(f"| {r['item']} | {r['expected']} | {r['actual']} | {r['verdict']} | {r['note']} |")
    lines.append("")
    lines.append("## 부서별 명단 (roster)")
    lines.append("")
    lines.append("| 부서 | 기대 | 실제 | 명단 |")
    lines.append("|---|---|---|---|")
    for dept, exp, actual, members in dept_rows:
        lines.append(f"| {dept} | {exp} | {actual} | {', '.join(members)} |")
    if problems:
        lines.append("")
        lines.append("## 불일치 목록")
        lines.append("")
        for p in problems:
            lines.append(f"- {p}")
    report = "\n".join(lines) + "\n"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(report, encoding="utf-8")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(
            {"passed": passed, "rows": rows, "problems": problems,
             "roster": depts, "sheets": sheet_by_file, "images": image_names},
            ensure_ascii=False, indent=2), encoding="utf-8")

    if not args.quiet:
        print(report)
    print(f"판정: {'통과' if passed else '실패'} (리포트: {args.out})")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
