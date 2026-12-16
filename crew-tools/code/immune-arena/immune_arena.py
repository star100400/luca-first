#!/usr/bin/env python3
"""immune_arena.py — 면역 아레나 (Immune Arena).

고장 난 Python 스크립트를 자동으로 치료하는 규칙 기반 자가 치유 도구.

동작 흐름 (heal):
  1. 대상 스크립트를 실행해 실패를 수집한다 (종료 코드, stderr 트레이스백,
     오류 유형 분류, 오류 서명 생성).
  2. 항체 DB(JSON)에서 같은 오류 서명을 찾으면 저장된 패치를 즉시 꺼내
     샌드박스에서 검증한 뒤 승격한다 (빠른 경로).
  3. 항체가 없거나 검증에 실패하면 규칙 기반 패치 후보들을 생성해
     아레나 경쟁을 벌인다: 각 후보를 샌드박스 복사본에 적용하고 대상
     스크립트와 관련 테스트를 실행한다. 통과한 후보만 승격 후보가 되며,
     여러 후보가 통과하면 가장 작은 변경을 우선한다.
  4. 승격 전에는 code_gate.py로 문법 게이트 검사를 통과해야 하고,
     원본 파일을 타임스탬프 백업으로 보존한 뒤에만 패치를 적용한다.
     백업에 실패하면 승격은 차단된다 (백업 없이는 승격 불가).
  5. 승격 후 원본을 다시 실행해 치유를 확인하고, 실패하면 백업으로
     롤백한다. 승격된 패치는 항체 DB에 저장된다.

패치 규칙 (7종):
  R1 missing-import        NameError/ImportError -> 누락 import 추가
  R2 relative-path-anchor  상대 경로를 스크립트 위치 기준으로 고정
  R3 encoding-fix          인코딩 오류 시 encoding/errors 보정
  R4 missing-file-create   없는 데이터 파일을 기본값으로 생성
  R5 permission-fix        권한 오류 시 chmod 복구
  R6 missing-dir-create    없는 출력 디렉터리 생성
  R7 syntax-fix            누락된 콜론/닫는 괄호 보정

사용법:
  python3 immune_arena.py heal broken.py
  python3 immune_arena.py heal broken.py --cwd /elsewhere --test test_broken.py
  python3 immune_arena.py heal broken.py --dry-run
  python3 immune_arena.py antibodies
  python3 immune_arena.py show "NameError:json"

종료 코드: 0=치유 완료/정상, 1=치유 실패, 2=사용법 오류, 3=승격 차단(백업/게이트)
"""
import argparse
import difflib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
DEFAULT_DB = TOOL_DIR / "antibody_db.json"
CODE_GATE = TOOL_DIR.parent / "code_gate.py"

# --------------------------------------------------------------------------
# 오류 수집과 분류
# --------------------------------------------------------------------------

ERROR_LINE_RE = re.compile(r"^([A-Za-z_][\w.]*?(?:Error|Exception)|SystemExit|KeyboardInterrupt):\s*(.*)$")
FILE_LINE_RE = re.compile(r'File "([^"]+)", line (\d+)')

CATEGORY_BY_TYPE = {
    "NameError": "name",
    "ModuleNotFoundError": "import",
    "ImportError": "import",
    "FileNotFoundError": "file-not-found",
    "PermissionError": "permission",
    "UnicodeDecodeError": "encoding",
    "UnicodeEncodeError": "encoding",
    "SyntaxError": "syntax",
    "IndentationError": "syntax",
    "TimeoutError": "timeout",
    "ZeroDivisionError": "runtime",
    "KeyError": "runtime",
    "IndexError": "runtime",
    "AttributeError": "runtime",
    "TypeError": "runtime",
    "ValueError": "runtime",
}


def run_target(script: Path, args: list, cwd: str | None, timeout: float) -> dict:
    """스크립트를 서브프로세스로 실행하고 결과를 수집한다."""
    cmd = [sys.executable, str(script), *args]
    r = {"command": " ".join(shlex.quote(c) for c in cmd), "exit_code": None,
         "stdout": "", "stderr": "", "timed_out": False, "elapsed_s": None}
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, cwd=cwd)
        r["exit_code"] = p.returncode
        r["stdout"] = p.stdout
        r["stderr"] = p.stderr
    except subprocess.TimeoutExpired as e:
        r["timed_out"] = True
        r["stdout"] = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        r["stderr"] = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    except Exception as e:  # noqa: BLE001
        r["stderr"] = f"{type(e).__name__}: {e}"
    r["elapsed_s"] = round(time.time() - t0, 3)
    return r


def classify_failure(run: dict, script: Path) -> dict:
    """실행 결과에서 오류 유형·분류·서명·실패 위치를 뽑아낸다."""
    stderr = run["stderr"] or ""
    lines = [ln.rstrip() for ln in stderr.splitlines() if ln.strip()]
    error_type, error_msg = None, ""
    for ln in reversed(lines):
        m = ERROR_LINE_RE.match(ln.strip())
        if m:
            error_type = m.group(1).split(".")[-1]
            error_msg = m.group(2).strip()
            break
    if run["timed_out"]:
        error_type, error_msg = "TimeoutError", "실행 시간 초과"
    if error_type is None:
        error_type = "NonZeroExit"
        error_msg = f"종료 코드 {run['exit_code']}"

    # 대상 스크립트 안의 실패 줄 번호 (트레이스백의 마지막 해당 항목)
    line_no = None
    for fname, lno in FILE_LINE_RE.findall(stderr):
        if Path(fname).name == script.name:
            line_no = int(lno)

    category = CATEGORY_BY_TYPE.get(error_type, "runtime")
    if error_type == "NonZeroExit":
        category = "exit-nonzero"

    info = {"exit_code": run["exit_code"], "error_type": error_type,
            "error_msg": error_msg, "category": category, "line_no": line_no,
            "stderr_tail": stderr[-2000:], "stdout_tail": (run["stdout"] or "")[-1000:],
            "timed_out": run["timed_out"]}
    info["signature"] = make_signature(info)
    return info


def make_signature(info: dict) -> str:
    """오류 패턴 서명: 같은 패턴 재발을 알아보는 항체 DB 키."""
    et, msg = info["error_type"], info["error_msg"]
    if et == "NameError":
        m = re.search(r"name '([^']+)'", msg)
        return f"NameError:{m.group(1) if m else '?'}"
    if et in ("ModuleNotFoundError", "ImportError"):
        m = re.search(r"No module named '([^']+)'", msg)
        return f"{et}:{m.group(1) if m else '?'}"
    if et == "FileNotFoundError":
        m = re.search(r"No such file or directory: '([^']+)'", msg)
        return f"FileNotFoundError:{Path(m.group(1)).name if m else '?'}"
    if et == "PermissionError":
        m = re.search(r"Permission denied: '([^']+)'", msg)
        return f"PermissionError:{Path(m.group(1)).name if m else '?'}"
    if et in ("UnicodeDecodeError", "UnicodeEncodeError"):
        m = re.search(r"'([^']+)' codec", msg)
        return f"{et}:{m.group(1) if m else 'unknown'}"
    if et in ("SyntaxError", "IndentationError"):
        if "expected ':'" in msg:
            return f"{et}:expected-colon"
        if "never closed" in msg or "unexpected EOF" in msg:
            return f"{et}:unclosed-bracket"
        return f"{et}:{re.sub(r'[^a-z0-9]+', '-', msg.lower())[:40]}"
    return f"{et}:{re.sub(r'[^a-z0-9]+', '-', msg.lower())[:40]}"


# --------------------------------------------------------------------------
# 소스 조작 도우미
# --------------------------------------------------------------------------

def import_insertion_index(lines: list) -> int:
    """import를 넣을 위치: shebang/인코딩 선언/모듈 docstring 뒤."""
    i = 0
    if i < len(lines) and lines[i].startswith("#!"):
        i += 1
    if i < len(lines) and re.search(r"coding[:=]", lines[i]):
        i += 1
    # 모듈 docstring 건너뛰기
    if i < len(lines) and lines[i].lstrip().startswith(('"""', "'''")):
        quote = lines[i].lstrip()[:3]
        if lines[i].count(quote) >= 2 and len(lines[i].strip()) > 3:
            i += 1
        else:
            i += 1
            while i < len(lines) and quote not in lines[i]:
                i += 1
            i += 1
    return i


def has_import(source: str, stmt: str) -> bool:
    return any(ln.strip() == stmt for ln in source.splitlines())


def insert_import(source: str, stmt: str) -> str:
    if has_import(source, stmt):
        return source
    lines = source.splitlines()
    idx = import_insertion_index(lines)
    lines.insert(idx, stmt)
    return "\n".join(lines) + "\n"


def indent_of(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def insert_before_line(source: str, line_no: int | None, new_lines: list,
                       fallback_after_imports: bool = True) -> str:
    lines = source.splitlines()
    if line_no and 1 <= line_no <= len(lines):
        ind = indent_of(lines[line_no - 1])
        for j, nl in enumerate(new_lines):
            lines.insert(line_no - 1 + j, (ind + nl) if nl else nl)
    elif fallback_after_imports:
        idx = import_insertion_index(lines)
        for j, nl in enumerate(new_lines):
            lines.insert(idx + j, nl)
    return "\n".join(lines) + "\n"


def diff_stats(old: str, new: str) -> dict:
    diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                     lineterm="", n=1))
    changed = [d for d in diff if d.startswith(("+", "-"))
               and not d.startswith(("+++", "---"))]
    return {"diff_lines": len(changed),
            "diff_chars": sum(len(d) for d in changed),
            "diff": "\n".join(diff)}


def make_candidate(rule_id: str, rule_name: str, description: str,
                   old: str, new: str, params: dict) -> dict | None:
    if new == old:
        return None
    stats = diff_stats(old, new)
    return {"rule_id": rule_id, "rule_name": rule_name,
            "description": description, "source": new, "params": params,
            "diff_lines": stats["diff_lines"], "diff_chars": stats["diff_chars"],
            "diff": stats["diff"], "passed": None, "exit_code": None,
            "test_exit_code": None, "error": None, "source_kind": "arena"}


# --------------------------------------------------------------------------
# 패치 규칙 (7종)
# --------------------------------------------------------------------------

NAME_TO_IMPORT = {
    "json": "import json", "os": "import os", "sys": "import sys",
    "re": "import re", "math": "import math", "random": "import random",
    "time": "import time", "Path": "from pathlib import Path",
    "datetime": "from datetime import datetime",
    "timedelta": "from datetime import timedelta",
    "date": "from datetime import date",
    "Counter": "from collections import Counter",
    "defaultdict": "from collections import defaultdict",
    "deque": "from collections import deque",
    "Decimal": "from decimal import Decimal",
    "argparse": "import argparse", "subprocess": "import subprocess",
    "shutil": "import shutil", "glob": "import glob",
    "hashlib": "import hashlib", "base64": "import base64",
    "csv": "import csv", "io": "import io", "uuid": "import uuid",
    "tempfile": "import tempfile", "itertools": "import itertools",
    "functools": "import functools", "string": "import string",
    "textwrap": "import textwrap", "urllib": "import urllib",
}


def rule_missing_import(source: str, info: dict, script: Path) -> list:
    cands = []
    et, msg = info["error_type"], info["error_msg"]
    if et == "NameError":
        m = re.search(r"name '([^']+)'", msg)
        if not m:
            return cands
        name = m.group(1)
        stmt = NAME_TO_IMPORT.get(name)
        if stmt is None and name in sys.stdlib_module_names:
            stmt = f"import {name}"
        if stmt is None:
            return cands
        cands.append(make_candidate(
            "R1", "missing-import", f"누락 import 추가: {stmt}",
            source, insert_import(source, stmt),
            {"name": name, "stmt": stmt, "variant": "minimal"}))
        verbose = insert_import(source, stmt)
        lines = verbose.splitlines()
        idx = lines.index(stmt)
        lines.insert(idx, "# [immune-arena:verbose] 자동 복구 import")
        lines.insert(idx + 2, "# (면역 아레나 R1 상세 변형)")
        cands.append(make_candidate(
            "R1", "missing-import", f"누락 import 추가(상세 변형): {stmt}",
            source, "\n".join(lines) + "\n",
            {"name": name, "stmt": stmt, "variant": "verbose"}))
    elif et in ("ModuleNotFoundError", "ImportError"):
        m = re.search(r"No module named '([^']+)'", msg)
        if not m:
            return cands
        mod = m.group(1).split(".")[0]
        bootstrap = insert_import(source, "import sys")
        bootstrap = insert_import(bootstrap, "from pathlib import Path as _ImmunePath")
        lines = bootstrap.splitlines()
        idx = import_insertion_index(lines)
        lines.insert(idx, "_sys_path_fix = str(_ImmunePath(__file__).resolve().parent)")
        lines.insert(idx + 1, "if _sys_path_fix not in sys.path: sys.path.insert(0, _sys_path_fix)")
        cands.append(make_candidate(
            "R1", "missing-import", f"모듈 탐색 경로 보정: {mod}",
            source, "\n".join(lines) + "\n",
            {"module": mod, "variant": "syspath"}))
    return [c for c in cands if c]


def _missing_path(info: dict) -> str | None:
    m = re.search(r"No such file or directory: '([^']+)'", info["error_msg"])
    return m.group(1) if m else None


def rule_relative_path_anchor(source: str, info: dict, script: Path) -> list:
    if info["error_type"] != "FileNotFoundError":
        return []
    path = _missing_path(info)
    if not path:
        return []
    # 소스 안의 경로 문자열 리터럴을 스크립트 위치 기준 표현식으로 교체
    pattern = re.compile(r"""(['"])""" + re.escape(path) + r"""\1""")
    if not pattern.search(source):
        return []
    replacement = f"(str(Path(__file__).parent / '{path}'))"
    new = pattern.sub(replacement, source)
    new = insert_import(new, "from pathlib import Path")
    c = make_candidate("R2", "relative-path-anchor",
                       f"상대 경로 고정: '{path}' -> 스크립트 위치 기준",
                       source, new, {"path": path})
    return [c] if c else []


def _patch_open_calls(source: str, encoding: str, errors: str | None = "replace") -> str:
    """encoding 인자 없는 open()/read_text()/write_text() 호출에 인코딩을 넣는다.

    errors=None이면 엄격 모드(기본 strict)로 인코딩만 지정한다.
    """
    out = []
    i = 0
    call_re = re.compile(r"\b(open|read_text|write_text)\s*\(")
    while True:
        m = call_re.search(source, i)
        if not m:
            out.append(source[i:])
            break
        # 괄호 균형 스캔
        depth, j, in_str = 0, m.end() - 1, None
        while j < len(source):
            ch = source[j]
            if in_str:
                if ch == in_str and source[j - 1] != "\\":
                    in_str = None
            elif ch in ("'", '"'):
                in_str = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        call_text = source[m.start(): j + 1]
        out.append(source[i: m.start()])
        if "encoding" in call_text:
            out.append(call_text)
        else:
            inner = call_text[: -1].rstrip()
            sep = "" if inner.endswith("(") else ", "
            kwargs = f"encoding='{encoding}'" + (f", errors='{errors}'" if errors else "")
            out.append(f"{inner}{sep}{kwargs})")
        i = j + 1
    return "".join(out)


def rule_encoding_fix(source: str, info: dict, script: Path) -> list:
    if info["error_type"] not in ("UnicodeDecodeError", "UnicodeEncodeError"):
        return []
    cands = []
    variants = [("cp949", "replace"), ("utf-8", "replace"), ("utf-8-sig", None)]
    for enc, errors in variants:
        new = _patch_open_calls(source, enc, errors)
        label = f"encoding='{enc}'" + (f", errors='{errors}'" if errors else " (엄격)")
        c = make_candidate("R3", "encoding-fix",
                           f"인코딩 보정: {label}",
                           source, new, {"encoding": enc, "errors": errors})
        if c:
            cands.append(c)
    return cands


DEFAULT_CONTENT = {".json": "{}", ".csv": "", ".txt": "", ".md": "",
                   ".ini": "", ".yaml": "", ".yml": "", ".log": ""}


def rule_missing_file_create(source: str, info: dict, script: Path) -> list:
    if info["error_type"] != "FileNotFoundError":
        return []
    path = _missing_path(info)
    if not path:
        return []
    default = DEFAULT_CONTENT.get(Path(path).suffix.lower(), "")
    guard = [
        "# [immune-arena] 없는 파일 기본값 생성",
        "from pathlib import Path as _ImmunePath",
        f"_immune_p = _ImmunePath('{path}')",
        "if not _immune_p.exists():",
        "    _immune_p.parent.mkdir(parents=True, exist_ok=True)",
        f"    _immune_p.write_text({default!r}, encoding='utf-8')",
    ]
    lines = source.splitlines()
    idx = import_insertion_index(lines)
    for j, g in enumerate(guard):
        lines.insert(idx + j, g)
    c = make_candidate("R4", "missing-file-create",
                       f"없는 파일 '{path}' 기본값({default!r})으로 생성",
                       source, "\n".join(lines) + "\n",
                       {"path": path, "default": default})
    return [c] if c else []


def rule_permission_fix(source: str, info: dict, script: Path) -> list:
    if info["error_type"] != "PermissionError":
        return []
    m = re.search(r"Permission denied: '([^']+)'", info["error_msg"])
    if not m:
        return []
    path = m.group(1)
    cands = []
    fix_a = ["try:", f"    __import__('os').chmod('{path}', 0o644)",
             "except Exception:", "    pass"]
    c = make_candidate("R5", "permission-fix",
                       f"권한 복구: chmod 0o644 '{path}'",
                       source, insert_before_line(source, info["line_no"], fix_a),
                       {"path": path, "variant": "chmod-file"})
    if c:
        cands.append(c)
    fix_b = ["try:", f"    __import__('os').chmod('{path}', 0o666)",
             f"    __import__('os').chmod(str(__import__('pathlib').Path('{path}').parent), 0o777)",
             "except Exception:", "    pass"]
    c = make_candidate("R5", "permission-fix",
                       f"권한 복구(파일+디렉터리): '{path}'",
                       source, insert_before_line(source, info["line_no"], fix_b),
                       {"path": path, "variant": "chmod-both"})
    if c:
        cands.append(c)
    return cands


def rule_missing_dir_create(source: str, info: dict, script: Path) -> list:
    if info["error_type"] != "FileNotFoundError":
        return []
    path = _missing_path(info)
    if not path or "/" not in path.replace("\\", "/"):
        return []
    parent = str(Path(path).parent)
    new = insert_import(source, "from pathlib import Path")
    # insert_import으로 줄이 밀릴 수 있으므로 실패 줄 번호를 보정한다
    shift = 1 if new != source else 0
    line_no = info["line_no"] + shift if info["line_no"] else None
    new = insert_before_line(new, line_no,
                             [f"Path('{parent}').mkdir(parents=True, exist_ok=True)"])
    c = make_candidate("R6", "missing-dir-create",
                       f"없는 디렉터리 생성: '{parent}'",
                       source, new, {"path": path, "parent": parent})
    return [c] if c else []


def rule_syntax_fix(source: str, info: dict, script: Path) -> list:
    if info["error_type"] not in ("SyntaxError", "IndentationError"):
        return []
    cands = []
    lines = source.splitlines()
    line_no = info["line_no"]
    if "expected ':'" in info["error_msg"] and line_no and 1 <= line_no <= len(lines):
        fixed = list(lines)
        fixed[line_no - 1] = fixed[line_no - 1].rstrip() + ":"
        c = make_candidate("R7", "syntax-fix",
                           f"누락된 콜론 추가 (줄 {line_no})",
                           source, "\n".join(fixed) + "\n",
                           {"kind": "colon", "line_no": line_no})
        if c:
            cands.append(c)
    if "never closed" in info["error_msg"] or "unexpected EOF" in info["error_msg"]:
        opens = source.count("(") - source.count(")")
        brackets = source.count("[") - source.count("]")
        braces = source.count("{") - source.count("}")
        suffix = ")" * max(opens, 0) + "]" * max(brackets, 0) + "}" * max(braces, 0)
        if suffix:
            c = make_candidate("R7", "syntax-fix",
                               f"닫는 괄호 보정: {suffix}",
                               source, source.rstrip() + suffix + "\n",
                               {"kind": "close-bracket", "suffix": suffix})
            if c:
                cands.append(c)
    return cands


RULES = [rule_missing_import, rule_relative_path_anchor, rule_encoding_fix,
         rule_missing_file_create, rule_permission_fix, rule_missing_dir_create,
         rule_syntax_fix]

RULE_BY_ID = {"R1": rule_missing_import, "R2": rule_relative_path_anchor,
              "R3": rule_encoding_fix, "R4": rule_missing_file_create,
              "R5": rule_permission_fix, "R6": rule_missing_dir_create,
              "R7": rule_syntax_fix}


def generate_candidates(source: str, info: dict, script: Path) -> list:
    cands, seen = [], set()
    for rule in RULES:
        for c in rule(source, info, script):
            if c["source"] not in seen:
                seen.add(c["source"])
                cands.append(c)
    return cands


def regenerate_from_antibody(entry: dict, source: str, info: dict,
                             script: Path) -> dict | None:
    """항체에 저장된 규칙·파라미터로 현재 소스에 맞는 패치를 재생성한다."""
    rule = RULE_BY_ID.get(entry.get("rule_id", ""))
    if rule is None:
        return None
    want_params = entry.get("params") or {}
    for c in rule(source, info, script):
        if all(c["params"].get(k) == v for k, v in want_params.items()
               if k in c["params"]):
            c["source_kind"] = "antibody"
            return c
    # 파라미터가 정확히 맞지 않아도 같은 규칙의 첫 후보를 시도한다
    cands = rule(source, info, script)
    if cands:
        cands[0]["source_kind"] = "antibody"
        return cands[0]
    return None


# --------------------------------------------------------------------------
# 항체 DB
# --------------------------------------------------------------------------

def load_db(db_path: Path) -> dict:
    if db_path.is_file():
        try:
            data = json.loads(db_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "entries" in data:
                return data
        except Exception:  # noqa: BLE001
            pass
    return {"version": 1, "entries": {}}


def save_db(db_path: Path, db: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, db_path)


def store_antibody(db_path: Path, info: dict, winner: dict, script: Path) -> dict:
    db = load_db(db_path)
    sig = info["signature"]
    entry = {"signature": sig, "error_type": info["error_type"],
             "category": info["category"], "rule_id": winner["rule_id"],
             "rule_name": winner["rule_name"], "params": winner["params"],
             "description": winner["description"], "diff": winner["diff"],
             "diff_lines": winner["diff_lines"], "diff_chars": winner["diff_chars"],
             "source_script": script.name,
             "promoted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
             "hits": 0, "last_used": None}
    old = db["entries"].get(sig)
    if old:
        entry["hits"] = old.get("hits", 0)
    db["entries"][sig] = entry
    save_db(db_path, db)
    return entry


def touch_antibody(db_path: Path, sig: str) -> None:
    db = load_db(db_path)
    if sig in db["entries"]:
        db["entries"][sig]["hits"] = db["entries"][sig].get("hits", 0) + 1
        db["entries"][sig]["last_used"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        save_db(db_path, db)


# --------------------------------------------------------------------------
# 아레나 (샌드박스 경쟁)
# --------------------------------------------------------------------------

def make_sandbox(script: Path) -> Path:
    """스크립트 디렉터리를 샌드박스로 복사한다 (원본 보호)."""
    sandbox = Path(tempfile.mkdtemp(prefix="immune-arena-"))
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".git",
                                    "*.bak.*", "antibody_db.json")
    try:
        shutil.copytree(script.parent, sandbox, dirs_exist_ok=True,
                        ignore=ignore)
    except Exception:  # noqa: BLE001
        shutil.copy2(script, sandbox / script.name)
    return sandbox


def arena_test(candidate: dict, script: Path, args: list, cwd: str | None,
               timeout: float, expect_exit: int, test_script: Path | None) -> dict:
    """후보 패치를 샌드박스 복사본에 적용해 실행 검증한다."""
    sandbox = make_sandbox(script)
    try:
        target = sandbox / script.name
        target.write_text(candidate["source"], encoding="utf-8")
        run = run_target(target, args, cwd, timeout)
        candidate["exit_code"] = run["exit_code"]
        ok = (run["exit_code"] == expect_exit) and not run["timed_out"]
        if not ok:
            finfo = classify_failure(run, target)
            candidate["error"] = f"{finfo['error_type']}: {finfo['error_msg']}"
        if ok and test_script is not None:
            trun = run_target(test_script, [str(target)], str(sandbox), timeout)
            candidate["test_exit_code"] = trun["exit_code"]
            if trun["exit_code"] != 0:
                ok = False
                candidate["error"] = f"관련 테스트 실패 (종료 코드 {trun['exit_code']})"
        candidate["passed"] = ok
        candidate["sandbox_script"] = str(target)
        candidate["_sandbox_dir"] = str(sandbox)
        return candidate
    except Exception as e:  # noqa: BLE001
        candidate["passed"] = False
        candidate["error"] = f"아레나 오류: {type(e).__name__}: {e}"
        shutil.rmtree(sandbox, ignore_errors=True)
        return candidate


def cleanup_sandbox(candidate: dict) -> None:
    d = candidate.pop("_sandbox_dir", None)
    if d:
        shutil.rmtree(d, ignore_errors=True)


def run_code_gate(script_path: Path) -> dict:
    """code_gate.py 문법 게이트로 승격 전 검사를 한다."""
    result = {"ran": False, "passed": None, "detail": ""}
    if not CODE_GATE.is_file():
        result["detail"] = "code_gate.py 없음 (검사 생략)"
        return result
    with tempfile.TemporaryDirectory(prefix="immune-gate-") as td:
        report = Path(td) / "gate_report.md"
        p = subprocess.run([sys.executable, str(CODE_GATE), str(script_path),
                            "--report", str(report)],
                           capture_output=True, text=True, timeout=60)
        result["ran"] = True
        result["passed"] = (p.returncode == 0)
        result["detail"] = (p.stdout + p.stderr).strip().splitlines()[0] if (p.stdout or p.stderr) else ""
    return result


def make_backup(script: Path, backup_dir: Path | None) -> Path:
    """원본을 타임스탬프 백업으로 보존한다. 실패 시 예외를 던진다."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest_dir = backup_dir if backup_dir is not None else script.parent
    dest_dir.mkdir(parents=True, exist_ok=True)
    backup = dest_dir / f"{script.name}.bak.{stamp}"
    n = 1
    while backup.exists():
        backup = dest_dir / f"{script.name}.bak.{stamp}.{n}"
        n += 1
    shutil.copy2(script, backup)
    if not backup.is_file() or backup.stat().st_size != script.stat().st_size:
        raise IOError(f"백업 검증 실패: {backup}")
    return backup


def promote(script: Path, winner: dict, backup_dir: Path | None,
            use_gate: bool) -> dict:
    """백업 필수 승격: 게이트 검사 -> 백업 -> 원자적 교체."""
    result = {"promoted": False, "blocked": False, "block_reason": None,
              "backup_path": None, "gate": None}
    if use_gate:
        sandbox_script = Path(winner.get("sandbox_script") or "")
        gate = run_code_gate(sandbox_script) if sandbox_script.is_file() \
            else {"ran": False, "passed": None, "detail": "샌드박스 스크립트 없음"}
        result["gate"] = gate
        if gate["ran"] and not gate["passed"]:
            result["blocked"] = True
            result["block_reason"] = f"code_gate 검사 실패: {gate['detail']}"
            return result
    try:
        backup = make_backup(script, backup_dir)
    except Exception as e:  # noqa: BLE001
        result["blocked"] = True
        result["block_reason"] = f"백업 실패로 승격 차단: {type(e).__name__}: {e}"
        return result
    result["backup_path"] = str(backup)
    tmp = script.with_suffix(script.suffix + ".immune.tmp")
    tmp.write_text(winner["source"], encoding="utf-8")
    os.replace(tmp, script)
    result["promoted"] = True
    return result


# --------------------------------------------------------------------------
# heal 본체
# --------------------------------------------------------------------------

def heal(script: Path, args: list, cwd: str | None, timeout: float,
         expect_exit: int, test_script: Path | None, db_path: Path,
         dry_run: bool, backup_dir: Path | None, use_gate: bool) -> dict:
    report = {"tool": "immune_arena.py", "script": str(script),
              "checked_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
              "healthy": False, "healed": False, "failure": None,
              "antibody_hit": False, "candidates": [], "winner": None,
              "promoted": False, "promotion_blocked": False,
              "block_reason": None, "backup_path": None, "gate": None,
              "post_check": None, "rolled_back": False,
              "db_path": str(db_path), "dry_run": dry_run}

    if not script.is_file():
        report["failure"] = {"error_type": "FileNotFoundError",
                             "error_msg": f"대상 스크립트 없음: {script}",
                             "category": "file-not-found", "signature": "FileNotFoundError:target",
                             "exit_code": None, "line_no": None}
        return report

    source = script.read_text(encoding="utf-8")
    run = run_target(script, args, cwd, timeout)
    if run["exit_code"] == expect_exit and not run["timed_out"]:
        report["healthy"] = True
        report["healed"] = True
        return report

    info = classify_failure(run, script)
    report["failure"] = info

    winner = None
    # 1) 항체 빠른 경로
    db = load_db(db_path)
    entry = db["entries"].get(info["signature"])
    if entry is not None:
        cand = regenerate_from_antibody(entry, source, info, script)
        if cand is not None:
            report["antibody_hit"] = True
            arena_test(cand, script, args, cwd, timeout, expect_exit, test_script)
            report["candidates"].append(_public_candidate(cand))
            if cand["passed"]:
                winner = cand
                touch_antibody(db_path, info["signature"])
            else:
                cleanup_sandbox(cand)
    # 2) 아레나 경쟁
    if winner is None:
        cands = generate_candidates(source, info, script)
        passed = []
        for cand in cands:
            arena_test(cand, script, args, cwd, timeout, expect_exit, test_script)
            report["candidates"].append(_public_candidate(cand))
            if cand["passed"]:
                passed.append(cand)
            else:
                cleanup_sandbox(cand)
        if passed:
            passed.sort(key=lambda c: (c["diff_lines"], c["diff_chars"],
                                       c["rule_id"]))
            winner = passed[0]
            for loser in passed[1:]:
                cleanup_sandbox(loser)

    if winner is None:
        return report

    report["winner"] = _public_candidate(winner)
    if dry_run:
        cleanup_sandbox(winner)
        report["healed"] = False
        return report

    promo = promote(script, winner, backup_dir, use_gate)
    cleanup_sandbox(winner)
    report["gate"] = promo["gate"]
    report["backup_path"] = promo["backup_path"]
    if promo["blocked"]:
        report["promotion_blocked"] = True
        report["block_reason"] = promo["block_reason"]
        return report
    report["promoted"] = promo["promoted"]

    # 승격 후 재검증: 실패하면 백업으로 롤백
    post = run_target(script, args, cwd, timeout)
    post_ok = (post["exit_code"] == expect_exit and not post["timed_out"])
    if post_ok and test_script is not None:
        trun = run_target(test_script, [str(script)], str(script.parent), timeout)
        post_ok = (trun["exit_code"] == 0)
    report["post_check"] = {"exit_code": post["exit_code"], "ok": post_ok,
                            "stdout_tail": (post["stdout"] or "")[-500:]}
    if not post_ok:
        shutil.copy2(promo["backup_path"], script)
        report["rolled_back"] = True
        report["promoted"] = False
        return report

    store_antibody(db_path, info, winner, script)
    report["healed"] = True
    return report


def _public_candidate(c: dict) -> dict:
    return {"rule_id": c["rule_id"], "rule_name": c["rule_name"],
            "description": c["description"], "params": c["params"],
            "diff_lines": c["diff_lines"], "diff_chars": c["diff_chars"],
            "passed": c["passed"], "exit_code": c["exit_code"],
            "test_exit_code": c["test_exit_code"], "error": c["error"],
            "source_kind": c["source_kind"]}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def print_summary(report: dict) -> None:
    print(f"[면역 아레나] 대상: {report['script']}")
    if report["healthy"]:
        print("  상태: 정상 (패치 불필요)")
        return
    f = report["failure"] or {}
    print(f"  실패 수집: {f.get('error_type')} ({f.get('category')}) "
          f"종료 코드 {f.get('exit_code')}, 서명 {f.get('signature')}")
    print(f"  항체 DB 적중: {'예' if report['antibody_hit'] else '아니오'}")
    for c in report["candidates"]:
        mark = "통과" if c["passed"] else "탈락"
        print(f"    [{mark}] {c['rule_id']} {c['rule_name']}: {c['description']} "
              f"(변경 {c['diff_lines']}줄/{c['diff_chars']}자, 출처 {c['source_kind']})")
    w = report["winner"]
    if w:
        print(f"  승격 후보: {w['rule_id']} {w['description']}")
    if report["dry_run"]:
        print("  드라이런: 승격하지 않음")
    if report["promotion_blocked"]:
        print(f"  승격 차단: {report['block_reason']}")
    if report["backup_path"]:
        print(f"  백업: {report['backup_path']}")
    if report["gate"] and report["gate"].get("ran"):
        print(f"  code_gate: {'통과' if report['gate']['passed'] else '실패'}")
    if report["rolled_back"]:
        print("  승격 후 검증 실패 -> 백업으로 롤백함")
    print(f"  최종: {'치유 완료' if report['healed'] else '치유 실패'}")


def main() -> int:
    ap = argparse.ArgumentParser(description="면역 아레나: 규칙 기반 자동 패치 경쟁·승격·항체 DB")
    sub = ap.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("heal", help="고장 난 스크립트를 치료한다")
    h.add_argument("script", help="대상 Python 스크립트")
    h.add_argument("--args", default="", help="대상 스크립트에 넘길 인자 문자열")
    h.add_argument("--cwd", default=None, help="실행 작업 디렉터리 (기본: 현재 디렉터리)")
    h.add_argument("--test", default=None, help="관련 테스트 스크립트 (인자로 대상 경로를 받음)")
    h.add_argument("--db", default=str(DEFAULT_DB), help="항체 DB JSON 경로")
    h.add_argument("--timeout", type=float, default=15.0, help="실행 타임아웃 초 (기본 15)")
    h.add_argument("--expect-exit", type=int, default=0, help="기대 종료 코드 (기본 0)")
    h.add_argument("--dry-run", action="store_true", help="아레나만 돌리고 승격하지 않음")
    h.add_argument("--backup-dir", default=None, help="백업 디렉터리 (기본: 스크립트 디렉터리)")
    h.add_argument("--no-code-gate", action="store_true", help="code_gate 승격 전 검사 생략")
    h.add_argument("--report", default=None, help="JSON 리포트 경로")

    a = sub.add_parser("antibodies", help="항체 DB 목록을 보여준다")
    a.add_argument("--db", default=str(DEFAULT_DB))

    s = sub.add_parser("show", help="특정 서명의 항체를 보여준다")
    s.add_argument("signature")
    s.add_argument("--db", default=str(DEFAULT_DB))

    args = ap.parse_args()

    if args.cmd == "antibodies":
        db = load_db(Path(args.db))
        print(f"항체 {len(db['entries'])}개 ({args.db})")
        for sig, e in sorted(db["entries"].items()):
            print(f"  {sig} -> {e['rule_id']} {e['description']} "
                  f"(적중 {e.get('hits', 0)}회, 승격 {e.get('promoted_at')})")
        return 0
    if args.cmd == "show":
        db = load_db(Path(args.db))
        entry = db["entries"].get(args.signature)
        if entry is None:
            print(f"항체 없음: {args.signature}")
            return 1
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0

    script = Path(args.script).resolve()
    extra_args = shlex.split(args.args) if args.args else []
    test_script = Path(args.test).resolve() if args.test else None
    backup_dir = Path(args.backup_dir) if args.backup_dir else None
    report = heal(script, extra_args, args.cwd, args.timeout, args.expect_exit,
                  test_script, Path(args.db), args.dry_run, backup_dir,
                  use_gate=not args.no_code_gate)
    print_summary(report)
    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                      encoding="utf-8")
        print(f"[면역 아레나] 리포트: {rp}")
    if report["healed"]:
        return 0
    if report["promotion_blocked"]:
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
