#!/usr/bin/env python3
"""code_gate.py — 루루 크루 코드 작성부 품질 게이트.

대상 Python 스크립트(들)에 대해 다음을 검사한다.
  1. 파일 존재 여부
  2. 문법 검사 (py_compile)
  3. 선택적 실행 테스트 (--run): 서브프로세스로 실행해 종료 코드 확인
  4. 출력 파일 검증 (--output): 존재, 비어 있지 않음, 형식(webp/png/json/md 등)

통과/실패는 종료 코드(0=통과, 1=실패)와 리포트 파일(Markdown + JSON)로 알린다.

사용 예:
  python3 code_gate.py my_script.py
  python3 code_gate.py a.py b.py --run --output result.webp --output report.json
  python3 code_gate.py gen.py --run --run-args "--out out.webp" --output out.webp
"""
import argparse
import json
import py_compile
import shlex
import subprocess
import sys
import time
from pathlib import Path

IMAGE_FORMATS = {".webp": "WEBP", ".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG",
                 ".gif": "GIF", ".bmp": "BMP"}


def check_script(path: Path) -> dict:
    r = {"script": str(path), "exists": path.is_file(), "syntax_ok": False,
         "syntax_error": None}
    if not r["exists"]:
        r["syntax_error"] = "파일이 없음"
        return r
    try:
        py_compile.compile(str(path), doraise=True)
        r["syntax_ok"] = True
    except py_compile.PyCompileError as e:
        r["syntax_error"] = str(e).strip()
    except Exception as e:  # noqa: BLE001
        r["syntax_error"] = f"{type(e).__name__}: {e}"
    return r


def run_script(path: Path, extra_args: list, timeout: float,
               expect_exit: int, cwd: str | None) -> dict:
    cmd = [sys.executable, str(path), *extra_args]
    r = {"command": " ".join(shlex.quote(c) for c in cmd),
         "ran": False, "exit_code": None, "ok": False,
         "stdout_tail": "", "stderr_tail": "", "elapsed_s": None, "error": None}
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, cwd=cwd)
        r["ran"] = True
        r["exit_code"] = p.returncode
        r["ok"] = (p.returncode == expect_exit)
        r["stdout_tail"] = p.stdout[-2000:]
        r["stderr_tail"] = p.stderr[-2000:]
        if not r["ok"]:
            r["error"] = f"종료 코드 {p.returncode} (기대 {expect_exit})"
    except subprocess.TimeoutExpired:
        r["error"] = f"타임아웃 {timeout}s 초과"
    except Exception as e:  # noqa: BLE001
        r["error"] = f"{type(e).__name__}: {e}"
    r["elapsed_s"] = round(time.time() - t0, 3)
    return r


def check_output(path: Path, min_size: int) -> dict:
    r = {"output": str(path), "exists": path.is_file(), "size": None,
         "format": None, "format_ok": False, "ok": False, "error": None,
         "detail": None}
    if not r["exists"]:
        r["error"] = "출력 파일이 없음"
        return r
    r["size"] = path.stat().st_size
    if r["size"] < max(1, min_size):
        r["error"] = f"파일 크기 {r['size']}B < 최소 {max(1, min_size)}B (비어 있음/너무 작음)"
        return r
    ext = path.suffix.lower()
    try:
        if ext in IMAGE_FORMATS:
            from PIL import Image
            with Image.open(path) as im:
                im.verify()
            with Image.open(path) as im:
                im.load()  # 전체 디코딩까지 강제: verify를 통과하는 절단 JPEG 등도 잡는다
                r["format"] = im.format
                r["detail"] = f"{im.size[0]}x{im.size[1]} {im.mode}"
            r["format_ok"] = (r["format"] == IMAGE_FORMATS[ext])
            if not r["format_ok"]:
                r["error"] = f"확장자 {ext} 기대 형식 {IMAGE_FORMATS[ext]}, 실제 {r['format']}"
        elif ext == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            r["format"] = "JSON"
            r["format_ok"] = True
            r["detail"] = f"최상위 타입 {type(data).__name__}" + (
                f", 키 {len(data)}개" if isinstance(data, dict) else
                f", 항목 {len(data)}개" if isinstance(data, list) else "")
        elif ext in (".md", ".txt", ".csv"):
            text = path.read_text(encoding="utf-8")
            r["format"] = ext.lstrip(".").upper()
            r["format_ok"] = bool(text.strip())
            r["detail"] = f"{len(text.splitlines())}줄, {len(text)}자"
            if not r["format_ok"]:
                r["error"] = "텍스트 내용이 비어 있음"
        else:
            r["format"] = ext.lstrip(".").upper() or "UNKNOWN"
            r["format_ok"] = True
            r["detail"] = "전용 형식 검사 없음 (존재·크기만 확인)"
    except Exception as e:  # noqa: BLE001
        r["error"] = f"형식 검증 실패: {type(e).__name__}: {e}"
        return r
    r["ok"] = bool(r["format_ok"])
    return r


def write_reports(report: dict, md_path: Path) -> Path:
    json_path = md_path.with_suffix(".json")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    verdict = "PASS" if report["passed"] else "FAIL"
    lines = [f"# code_gate 리포트 — {verdict}", "",
             f"- 검사 시각: {report['checked_at']}",
             f"- 최종 판정: **{verdict}** (실패 {report['fail_count']}건)", "",
             "## 스크립트 검사", ""]
    for s in report["scripts"]:
        mark = "✅" if s["syntax_ok"] else "❌"
        lines.append(f"- {mark} `{s['script']}` — 문법 {'정상' if s['syntax_ok'] else '오류'}")
        if s["syntax_error"]:
            lines.append(f"  - 오류: {s['syntax_error']}")
        run = s.get("run")
        if run:
            lines.append(f"  - 실행: `{' '.join([run['command']])}` → 종료 코드 "
                         f"{run['exit_code']} ({run['elapsed_s']}s) "
                         f"{'정상' if run['ok'] else '실패'}")
            if run["error"]:
                lines.append(f"  - 실행 오류: {run['error']}")
            if run["stderr_tail"].strip():
                lines.append(f"  - stderr 끝부분: `{run['stderr_tail'].strip()[-300:]}`")
    if report["outputs"]:
        lines += ["", "## 출력 파일 검사", ""]
        for o in report["outputs"]:
            mark = "✅" if o["ok"] else "❌"
            lines.append(f"- {mark} `{o['output']}` — {o['size']}B, "
                         f"형식 {o['format']}, {o['detail'] or ''}")
            if o["error"]:
                lines.append(f"  - 오류: {o['error']}")
    if report["failures"]:
        lines += ["", "## 실패 목록", ""] + [f"- {f}" for f in report["failures"]]
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return json_path


def main() -> int:
    ap = argparse.ArgumentParser(description="코드 품질 게이트: 문법·실행·출력 파일 검증")
    ap.add_argument("scripts", nargs="+", help="검사할 Python 스크립트 경로(들)")
    ap.add_argument("--run", action="store_true",
                    help="문법 검사를 통과한 스크립트를 실제로 실행한다")
    ap.add_argument("--run-args", default="",
                    help="--run 시 스크립트에 넘길 인자 문자열 (예: \"--out x.webp\")")
    ap.add_argument("--timeout", type=float, default=120.0,
                    help="스크립트 실행 타임아웃 초 (기본 120)")
    ap.add_argument("--expect-exit", type=int, default=0,
                    help="실행 시 기대 종료 코드 (기본 0)")
    ap.add_argument("--cwd", default=None, help="실행 작업 디렉터리")
    ap.add_argument("--output", action="append", default=[], metavar="FILE",
                    help="검증할 출력 파일 (반복 지정 가능)")
    ap.add_argument("--min-size", type=int, default=1,
                    help="출력 파일 최소 크기 바이트 (기본 1)")
    ap.add_argument("--report", default="code_gate_report.md",
                    help="Markdown 리포트 경로 (같은 이름의 .json도 함께 생성, 기본 code_gate_report.md)")
    args = ap.parse_args()

    extra_args = shlex.split(args.run_args) if args.run_args else []
    report = {"tool": "code_gate.py",
              "checked_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
              "scripts": [], "outputs": [], "failures": []}

    for s in args.scripts:
        path = Path(s)
        entry = check_script(path)
        if not entry["syntax_ok"]:
            report["failures"].append(f"{s}: 문법 검사 실패 — {entry['syntax_error']}")
        elif args.run:
            entry["run"] = run_script(path, extra_args, args.timeout,
                                      args.expect_exit, args.cwd)
            if not entry["run"]["ok"]:
                report["failures"].append(f"{s}: 실행 실패 — {entry['run']['error']}")
        report["scripts"].append(entry)

    for o in args.output:
        entry = check_output(Path(o), args.min_size)
        report["outputs"].append(entry)
        if not entry["ok"]:
            report["failures"].append(f"{o}: 출력 검증 실패 — {entry['error']}")

    report["fail_count"] = len(report["failures"])
    report["passed"] = report["fail_count"] == 0
    json_path = write_reports(report, Path(args.report))

    verdict = "PASS" if report["passed"] else "FAIL"
    print(f"[code_gate] {verdict} — 스크립트 {len(report['scripts'])}개, "
          f"출력 {len(report['outputs'])}개, 실패 {report['fail_count']}건")
    for f in report["failures"]:
        print(f"  FAIL: {f}")
    print(f"[code_gate] 리포트: {args.report} / {json_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
