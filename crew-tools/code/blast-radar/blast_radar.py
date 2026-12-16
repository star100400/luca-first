#!/usr/bin/env python3
"""blast_radar.py — 루루 크루 코드 작성부 특화 기능 「블래스트 레이더」.

변경 전에 영향 범위를 예측하고, 그림자 실행으로 안전성을 확인한다.

  1. 스캔: Python 코드베이스를 ast로 파싱해 import 그래프와
     함수/클래스 정의·호출(참조) 그래프를 구축한다.
  2. 영향 분석: 특정 파일/함수를 바꾸면 어디까지 번지는지
     역방향 의존성(전 이 import, 호출 지점)으로 계산하고 위험 점수를 낸다.
  3. 그림자 실행: 코드베이스를 임시 디렉터리에 복사해 변경을 적용하고
     관련 테스트만 골라 실행한다. 원본은 절대 건드리지 않으며 해시로 검증한다.
  4. 리포트: 영향 범위, 위험 점수 요인, 그림자 실행 결과, unified diff를
     Markdown + JSON으로 출력한다.

사용 예:
  python3 blast_radar.py scan --root ./myapp
  python3 blast_radar.py analyze --root ./myapp --target core.py
  python3 blast_radar.py analyze --root ./myapp --target core.py --function Engine.ignite
  python3 blast_radar.py shadow --root ./myapp --target core.py --change-file new_core.py
  python3 blast_radar.py shadow --root ./myapp --target core.py --replace "return a + b" "return a - b"

종료 코드: 0=정상(그림자 통과 포함), 1=그림자 실행 실패 또는 --fail-on-risk 도달,
2=사용법/대상 오류(없는 파일·함수, 교체 문자열 없음 등).

연동: 같은 부서의 code_gate.py(../code_gate.py)가 있으면 그림자 사본의
변경 파일 문법 검사를 그 게이트로 수행하고 결과를 리포트에 포함한다.
없으면 py_compile로 대체한다.
"""
import argparse
import ast
import difflib
import hashlib
import importlib.util
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path

IGNORE_DIRS = {"__pycache__", ".git", ".hg", ".svn", ".venv", "venv",
               "node_modules", ".pytest_cache", ".mypy_cache", "dist", "build"}
RISK_LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]


# ------------------------------------------------------------------ 유틸
def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rel_posix(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return str(path)


def is_test_file(rel: str) -> bool:
    p = Path(rel)
    if p.name == "conftest.py":
        return False
    return (p.name.startswith("test_") or p.name.endswith("_test.py")
            or "tests" in p.parts or "test" in p.parts)


def module_name_for(root: Path, path: Path) -> str:
    rel = path.resolve().relative_to(root.resolve())
    parts = list(rel.parts)
    stem = Path(parts[-1]).stem
    mod_parts = parts[:-1] if stem == "__init__" else parts[:-1] + [stem]
    return ".".join(mod_parts)


def package_of(root: Path, path: Path) -> str:
    mod = module_name_for(root, path)
    if path.name == "__init__.py":
        return mod
    return mod.rsplit(".", 1)[0] if "." in mod else ""


# ------------------------------------------------------------------ 스캔
class FileInfo:
    def __init__(self, root: Path, path: Path):
        self.path = path
        self.rel = rel_posix(root, path)
        self.module = module_name_for(root, path)
        self.package = package_of(root, path)
        self.parse_error = None
        self.tree = None
        self.imports = {}          # local name -> {kind, module, file(rel)|None, orig}
        self.star_import_files = []  # rel 목록
        self.import_edges = set()  # 이 파일이 import하는 내부 파일 rel 집합
        self.defs = []             # {name, qualname, kind, lineno, end_lineno, signature}
        self.calls = []            # 호출/참조 지점


def signature_of(node) -> tuple:
    a = node.args
    pos = tuple(x.arg for x in list(a.posonlyargs) + list(a.args))
    kwonly = tuple(x.arg for x in a.kwonlyargs)
    return (pos, kwonly, a.vararg is not None, a.kwarg is not None,
            len(a.defaults))


class DefCollector(ast.NodeVisitor):
    def __init__(self):
        self.stack = []
        self.defs = []

    def _record(self, node, kind):
        qual = ".".join(self.stack + [node.name])
        sig = None
        if kind in ("function", "method"):
            sig = signature_of(node)
        self.defs.append({
            "name": node.name, "qualname": qual, "kind": kind,
            "lineno": node.lineno,
            "end_lineno": getattr(node, "end_lineno", node.lineno),
            "signature": sig,
        })
        self.stack.append(node.name)
        self.generic_visit(node)
        self.stack.pop()

    def visit_ClassDef(self, node):
        self._record(node, "class")

    def visit_FunctionDef(self, node):
        kind = "method" if self.stack else "function"
        self._record(node, kind)

    visit_AsyncFunctionDef = visit_FunctionDef


class Codebase:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.files = {}            # rel -> FileInfo
        self.module_map = {}       # module name -> rel
        self.reverse_imports = defaultdict(set)  # rel -> import하는 파일 rel 집합
        self.parse_errors = []

    # ---- 모듈 해석
    def resolve_module(self, mod: str):
        """모듈 문자열을 내부 파일 rel로 해석. 없으면 None (외부 모듈)."""
        if not mod:
            return None
        parts = mod.split(".")
        for i in range(len(parts), 0, -1):
            cand = ".".join(parts[:i])
            if cand in self.module_map:
                return self.module_map[cand]
        return None

    def scan(self):
        py_files = []
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
            for fn in sorted(filenames):
                if fn.endswith(".py"):
                    py_files.append(Path(dirpath) / fn)
        for path in py_files:
            info = FileInfo(self.root, path)
            self.files[info.rel] = info
            if info.module:
                self.module_map.setdefault(info.module, info.rel)
        for info in self.files.values():
            self._parse(info)
        for info in self.files.values():
            if info.tree is not None:
                self._collect_imports(info)
                dc = DefCollector()
                dc.visit(info.tree)
                info.defs = dc.defs
        for info in self.files.values():
            if info.tree is not None:
                self._collect_calls(info)
        for rel, info in self.files.items():
            for dep in info.import_edges:
                self.reverse_imports[dep].add(rel)
        return self

    def _parse(self, info: FileInfo):
        try:
            src = info.path.read_text(encoding="utf-8")
            info.tree = ast.parse(src, filename=info.rel)
        except SyntaxError as e:
            info.parse_error = f"SyntaxError: {e.msg} (line {e.lineno})"
            self.parse_errors.append({"file": info.rel, "error": info.parse_error})
        except Exception as e:  # noqa: BLE001
            info.parse_error = f"{type(e).__name__}: {e}"
            self.parse_errors.append({"file": info.rel, "error": info.parse_error})

    def _collect_imports(self, info: FileInfo):
        for node in ast.walk(info.tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    target = self.resolve_module(a.name)
                    local = a.asname or a.name.split(".")[0]
                    info.imports[local] = {"kind": "module", "module": a.name,
                                           "file": target, "orig": None}
                    if target:
                        info.import_edges.add(target)
            elif isinstance(node, ast.ImportFrom):
                base = self._from_base(info, node)
                base_file = self.resolve_module(base) if base else None
                for a in node.names:
                    if a.name == "*":
                        if base_file:
                            info.star_import_files.append(base_file)
                            info.import_edges.add(base_file)
                        continue
                    sub = f"{base}.{a.name}" if base else a.name
                    sub_file = self.module_map.get(sub)
                    local = a.asname or a.name
                    if sub_file:
                        info.imports[local] = {"kind": "module", "module": sub,
                                               "file": sub_file, "orig": None}
                        info.import_edges.add(sub_file)
                    else:
                        info.imports[local] = {"kind": "name", "module": base,
                                               "file": base_file, "orig": a.name}
                        if base_file:
                            info.import_edges.add(base_file)

    def _from_base(self, info: FileInfo, node: ast.ImportFrom):
        if node.level and node.level > 0:
            pkg_parts = info.package.split(".") if info.package else []
            up = node.level - 1
            if up:
                pkg_parts = pkg_parts[:-up] if up <= len(pkg_parts) else []
            base_parts = pkg_parts + ([node.module] if node.module else [])
            return ".".join(p for p in base_parts if p) or None
        return node.module

    # ---- 호출 해석
    def _defs_named(self, name: str):
        out = []
        for rel, info in self.files.items():
            for d in info.defs:
                if d["name"] == name:
                    out.append((rel, d["qualname"]))
        return out

    def _resolve_callee(self, info: FileInfo, expr, enclosing_class):
        """(resolved_file, resolved_qualname, confidence, candidates) 반환."""
        if isinstance(expr, ast.Name):
            name = expr.id
            imp = info.imports.get(name)
            if imp and imp["kind"] == "name" and imp["file"]:
                return imp["file"], imp["orig"], "exact", []
            if imp and imp["kind"] == "module" and imp["file"]:
                return imp["file"], None, "exact", []
            # 같은 파일 정의 (최상위 우선)
            same = [d for d in info.defs if d["name"] == name]
            if same:
                top = [d for d in same if "." not in d["qualname"]]
                pick = (top or same)[0]
                return info.rel, pick["qualname"], "exact", []
            # star import
            for sf in info.star_import_files:
                for d in self.files[sf].defs:
                    if d["name"] == name:
                        return sf, d["qualname"], "exact", []
            return None, None, "unresolved", []
        if isinstance(expr, ast.Attribute):
            chain = []
            cur = expr
            while isinstance(cur, ast.Attribute):
                chain.append(cur.attr)
                cur = cur.value
            chain.reverse()
            if isinstance(cur, ast.Name):
                base = cur.id
                if base == "self" and enclosing_class:
                    return info.rel, f"{enclosing_class}.{chain[-1]}", "exact", []
                imp = info.imports.get(base)
                if imp and imp["kind"] == "module" and imp["file"]:
                    if len(chain) == 1:
                        f = imp["file"]
                        known = any(d["qualname"] == chain[0]
                                    for d in self.files[f].defs)
                        return f, chain[0], ("exact" if known else "possible"), []
                    # pkg.mod.func 형태
                    mod = imp["module"] + "." + ".".join(chain[:-1])
                    f = self.resolve_module(mod)
                    if f:
                        return f, chain[-1], "exact", []
                if imp and imp["kind"] == "name" and imp["file"]:
                    # from m import Engine; Engine.method() 등
                    return imp["file"], f"{imp['orig']}.{chain[-1]}", "exact", []
                if imp:
                    # 외부 모듈/외부 이름의 속성 호출 (예: unittest.main)
                    # 내부 정의와 이름만으로 매칭하지 않는다.
                    return None, chain[-1], "external", []
                # 같은 파일에 정의된 클래스명.method()
                if any(d["kind"] == "class" and d["name"] == base
                       for d in info.defs):
                    return info.rel, f"{base}.{chain[-1]}", "exact", []
            # 인스턴스 메서드 호출 등: 메서드 정의만 후보로 탐색
            # (최상위 함수는 Name/모듈 속성으로 호출되므로 후보에서 제외)
            cands = self._defs_named(chain[-1])
            pool = [(r, q) for r, q in cands if "." in q]
            if len(pool) == 1:
                return pool[0][0], pool[0][1], "unique-name", []
            if len(pool) > 1:
                return None, None, "possible", [f"{r}:{q}" for r, q in pool]
            return None, None, "unresolved", []
        return None, None, "unresolved", []

    def _collect_calls(self, info: FileInfo):
        call_func_ids = set()
        for node in ast.walk(info.tree):
            if isinstance(node, ast.Call):
                call_func_ids.add(id(node.func))

        class Visitor(ast.NodeVisitor):
            def __init__(self, outer):
                self.outer = outer
                self.func_stack = []
                self.class_stack = []

            def _caller(self):
                return ".".join(self.func_stack) if self.func_stack else "<module>"

            def _add(self, node, expr, kind):
                f, q, conf, cands = self.outer._resolve_callee(
                    info, expr, self.class_stack[-1] if self.class_stack else None)
                try:
                    raw = ast.unparse(expr)
                except Exception:  # noqa: BLE001
                    raw = type(expr).__name__
                info.calls.append({
                    "file": info.rel, "lineno": node.lineno,
                    "caller": self._caller(), "callee_raw": raw,
                    "resolved_file": f, "resolved_qualname": q,
                    "confidence": conf, "candidates": cands, "kind": kind,
                })

            def visit_ClassDef(self, node):
                self.class_stack.append(node.name)
                self.generic_visit(node)
                self.class_stack.pop()

            def visit_FunctionDef(self, node):
                self.func_stack.append(node.name)
                self.generic_visit(node)
                self.func_stack.pop()

            visit_AsyncFunctionDef = visit_FunctionDef

            def visit_Call(self, node):
                self._add(node, node.func, "call")
                self.generic_visit(node)

            def visit_Name(self, node):
                if (isinstance(node.ctx, ast.Load)
                        and id(node) not in call_func_ids):
                    imp = info.imports.get(node.id)
                    same = any(d["name"] == node.id for d in info.defs)
                    if (imp and imp["kind"] == "name") or same:
                        self._add(node, node, "ref")
                self.generic_visit(node)

        Visitor(self).visit(info.tree)

    # ---- 그래프 질의
    def transitive_importers(self, target_rel: str):
        """역방향 BFS. {rel: depth} (target 자신 제외, 순환 안전)."""
        depth = {}
        seen = {target_rel}
        dq = deque([(target_rel, 0)])
        while dq:
            cur, d = dq.popleft()
            for imp in sorted(self.reverse_imports.get(cur, ())):
                if imp not in seen:
                    seen.add(imp)
                    depth[imp] = d + 1
                    dq.append((imp, d + 1))
        return depth

    def forward_closure(self, rel: str):
        seen = set()
        dq = deque([rel])
        while dq:
            cur = dq.popleft()
            for dep in self.files[cur].import_edges if cur in self.files else ():
                if dep not in seen:
                    seen.add(dep)
                    dq.append(dep)
        return seen

    def call_sites_for(self, target_rel: str, target_qual):
        exact, possible = [], []
        for info in self.files.values():
            for c in info.calls:
                if target_qual:
                    if (c["resolved_file"] == target_rel
                            and c["resolved_qualname"] == target_qual
                            and c["confidence"] in ("exact", "unique-name")):
                        exact.append(c)
                    elif f"{target_rel}:{target_qual}" in c["candidates"]:
                        possible.append(c)
                else:
                    if c["resolved_file"] == target_rel and c["resolved_qualname"]:
                        exact.append(c)
                    elif any(x.startswith(target_rel + ":")
                             for x in c["candidates"]):
                        possible.append(c)
        return exact, possible

    def summary(self):
        return {
            "files_scanned": len(self.files),
            "modules": len(self.module_map),
            "import_edges": sum(len(i.import_edges) for i in self.files.values()),
            "definitions": sum(len(i.defs) for i in self.files.values()),
            "call_sites": sum(len(i.calls) for i in self.files.values()),
            "parse_errors": self.parse_errors,
        }


# ------------------------------------------------------------------ 영향/위험
def analyze_impact(cb: Codebase, target_rel: str, target_qual):
    depth_map = cb.transitive_importers(target_rel)
    direct = sorted(r for r, d in depth_map.items() if d == 1)
    exact_calls, possible_calls = cb.call_sites_for(target_rel, target_qual)
    call_files = {c["file"] for c in exact_calls + possible_calls}

    affected = {target_rel} | set(depth_map) | call_files
    for cf in list(call_files):
        affected |= set(cb.transitive_importers(cf))
    max_depth = max(depth_map.values(), default=0)

    # 관련 테스트: 테스트 파일의 전이 import가 영향권과 겹치면 관련
    related_tests = []
    test_closures = {}
    for rel in sorted(cb.files):
        if is_test_file(rel):
            closure = cb.forward_closure(rel)
            test_closures[rel] = closure
            if rel in affected or (closure & affected):
                related_tests.append(rel)

    affected_sorted = sorted(affected)
    non_test_affected = [r for r in affected_sorted if not is_test_file(r)]
    covered = set()
    for t in related_tests:
        covered |= test_closures[t]
    covered_count = len([r for r in non_test_affected if r in covered])
    coverage_ratio = (covered_count / len(non_test_affected)
                      if non_test_affected else 1.0)

    return {
        "direct_importers": direct,
        "transitive_importers": sorted(depth_map),
        "importer_depth": {k: depth_map[k] for k in sorted(depth_map)},
        "max_depth": max_depth,
        "call_sites": exact_calls,
        "possible_call_sites": possible_calls,
        "affected_files": affected_sorted,
        "related_tests": related_tests,
        "coverage_ratio": round(coverage_ratio, 3),
    }


def change_analysis(old_src: str, new_src: str):
    old_lines = old_src.splitlines()
    new_lines = new_src.splitlines()
    diff_lines = list(difflib.unified_diff(
        old_lines, new_lines, fromfile="a/target", tofile="b/target",
        lineterm=""))
    changed = sum(1 for l in diff_lines
                  if (l.startswith("+") or l.startswith("-"))
                  and not l.startswith("+++") and not l.startswith("---"))
    result = {"changed_lines": changed, "total_lines": max(len(old_lines), 1),
              "diff": "\n".join(diff_lines), "syntax_ok": True,
              "syntax_error": None, "removed_defs": [], "added_defs": [],
              "signature_changed": []}
    try:
        new_tree = ast.parse(new_src)
    except SyntaxError as e:
        result["syntax_ok"] = False
        result["syntax_error"] = f"SyntaxError: {e.msg} (line {e.lineno})"
        return result
    try:
        old_tree = ast.parse(old_src)
    except SyntaxError:
        old_tree = None
    if old_tree is not None:
        oc, nc = DefCollector(), DefCollector()
        oc.visit(old_tree)
        nc.visit(new_tree)
        old_map = {d["qualname"]: d for d in oc.defs}
        new_map = {d["qualname"]: d for d in nc.defs}
        result["removed_defs"] = sorted(set(old_map) - set(new_map))
        result["added_defs"] = sorted(set(new_map) - set(old_map))
        for q in sorted(set(old_map) & set(new_map)):
            if old_map[q]["signature"] != new_map[q]["signature"]:
                result["signature_changed"].append(q)
    return result


def risk_score(impact: dict, change: dict | None):
    n_affected = len(impact["affected_files"])
    n_direct = len(impact["direct_importers"])
    n_calls = len(impact["call_sites"]) + len(impact["possible_call_sites"])
    factors = {}
    factors["affected_files_points"] = min(30, n_affected * 4)
    factors["direct_importers_points"] = min(20, n_direct * 5)
    factors["call_sites_points"] = min(15, n_calls * 2)
    factors["depth_points"] = min(10, impact["max_depth"] * 3)
    if change is not None:
        ratio = change["changed_lines"] / change["total_lines"]
        factors["change_scale_points"] = round(min(15, ratio * 30), 1)
        api = 0
        if change["signature_changed"]:
            api += 15
        if change["removed_defs"]:
            api += 20
        factors["api_break_points"] = api
    else:
        factors["change_scale_points"] = 0
        factors["api_break_points"] = 0
    if not impact["related_tests"]:
        factors["coverage_gap_points"] = 15
    elif impact["coverage_ratio"] < 0.5:
        factors["coverage_gap_points"] = 8
    elif impact["coverage_ratio"] < 1.0:
        factors["coverage_gap_points"] = 4
    else:
        factors["coverage_gap_points"] = 0
    score = round(min(100, sum(factors.values())), 1)
    if score < 30:
        level = "LOW"
    elif score < 55:
        level = "MEDIUM"
    elif score < 80:
        level = "HIGH"
    else:
        level = "CRITICAL"
    return {"score": score, "level": level, "factors": factors,
            "inputs": {"affected_files": n_affected,
                       "direct_importers": n_direct,
                       "call_sites": n_calls,
                       "max_depth": impact["max_depth"],
                       "related_tests": len(impact["related_tests"]),
                       "coverage_ratio": impact["coverage_ratio"]}}


# ------------------------------------------------------------------ 그림자 실행
def find_code_gate():
    cand = Path(__file__).resolve().parent.parent / "code_gate.py"
    return cand if cand.is_file() else None


def gate_syntax_check(shadow_target: Path, workdir: Path):
    """code_gate.py 연동 문법 검사. 게이트가 없으면 py_compile 대체."""
    gate = find_code_gate()
    if gate is not None:
        report_md = workdir / "shadow_gate_report.md"
        try:
            p = subprocess.run(
                [sys.executable, str(gate), str(shadow_target),
                 "--report", str(report_md)],
                capture_output=True, text=True, timeout=60)
            jp = report_md.with_suffix(".json")
            if jp.is_file():
                rep = json.loads(jp.read_text(encoding="utf-8"))
                s = rep["scripts"][0]
                return {"ok": bool(s["syntax_ok"]), "error": s["syntax_error"],
                        "via": "code_gate.py", "gate_exit": p.returncode}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"code_gate 실행 실패: {e}",
                    "via": "code_gate.py", "gate_exit": None}
    try:
        py_compile.compile(str(shadow_target), doraise=True)
        return {"ok": True, "error": None, "via": "py_compile", "gate_exit": None}
    except py_compile.PyCompileError as e:
        return {"ok": False, "error": str(e).strip(), "via": "py_compile",
                "gate_exit": None}


def run_shadow_tests(shadow_root: Path, related_tests: list,
                     target_module: str, timeout: float):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(shadow_root) + os.pathsep + env.get("PYTHONPATH", "")
    result = {"runner": None, "ran": False, "passed": 0, "failed": 0,
              "ok": False, "details": [], "stdout_tail": "", "stderr_tail": "",
              "error": None, "smoke_import": None}
    if related_tests:
        if importlib.util.find_spec("pytest") is not None:
            result["runner"] = "pytest"
            cmd = [sys.executable, "-m", "pytest", "-q", "-p",
                   "no:cacheprovider", *related_tests]
            try:
                p = subprocess.run(cmd, capture_output=True, text=True,
                                   timeout=timeout, cwd=str(shadow_root), env=env)
                result["ran"] = True
                result["stdout_tail"] = p.stdout[-3000:]
                result["stderr_tail"] = p.stderr[-2000:]
                m = re.search(r"(\d+) passed", p.stdout)
                result["passed"] = int(m.group(1)) if m else 0
                m = re.search(r"(\d+) failed", p.stdout)
                result["failed"] = int(m.group(1)) if m else 0
                m = re.search(r"(\d+) error", p.stdout)
                if m:
                    result["failed"] += int(m.group(1))
                result["ok"] = (p.returncode == 0)
                result["details"] = [{"test": t, "ok": result["ok"]}
                                     for t in related_tests]
            except subprocess.TimeoutExpired:
                result["error"] = f"테스트 타임아웃 {timeout}s 초과"
            return result
        result["runner"] = "direct"
        result["ran"] = True
        all_ok = True
        for t in related_tests:
            entry = {"test": t, "ok": False, "exit_code": None,
                     "stdout_tail": "", "stderr_tail": "", "error": None}
            # 중첩 앱(tests/가 앱 루트 하위)에서도 import가 되도록
            # 테스트 파일의 조상 디렉터리들을 PYTHONPATH에 포함한다.
            test_env = dict(env)
            ancestors = [str(shadow_root)]
            parent = Path(t).parent
            while str(parent) != ".":
                ancestors.append(str(shadow_root / parent))
                parent = parent.parent
            test_env["PYTHONPATH"] = os.pathsep.join(
                ancestors + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
            try:
                p = subprocess.run([sys.executable, t], capture_output=True,
                                   text=True, timeout=timeout,
                                   cwd=str(shadow_root), env=test_env)
                entry["exit_code"] = p.returncode
                entry["ok"] = (p.returncode == 0)
                entry["stdout_tail"] = p.stdout[-1500:]
                entry["stderr_tail"] = p.stderr[-1500:]
                if not entry["ok"]:
                    entry["error"] = f"종료 코드 {p.returncode}"
            except subprocess.TimeoutExpired:
                entry["error"] = f"타임아웃 {timeout}s 초과"
            except Exception as e:  # noqa: BLE001
                entry["error"] = f"{type(e).__name__}: {e}"
            if entry["ok"]:
                result["passed"] += 1
            else:
                result["failed"] += 1
                all_ok = False
            result["details"].append(entry)
        result["ok"] = all_ok
        return result
    # 관련 테스트 없음: 스모크 import로 대체
    result["runner"] = "smoke-import"
    if target_module:
        try:
            p = subprocess.run(
                [sys.executable, "-c", f"import {target_module}"],
                capture_output=True, text=True, timeout=timeout,
                cwd=str(shadow_root), env=env)
            result["ran"] = True
            result["smoke_import"] = {"module": target_module,
                                      "ok": p.returncode == 0,
                                      "stderr_tail": p.stderr[-1500:]}
            result["ok"] = (p.returncode == 0)
            if result["ok"]:
                result["passed"] = 1
            else:
                result["failed"] = 1
                result["error"] = f"스모크 import 실패: {target_module}"
        except subprocess.TimeoutExpired:
            result["error"] = f"스모크 import 타임아웃 {timeout}s 초과"
    else:
        result["error"] = "관련 테스트 없음, 모듈명 불명이라 스모크 import 생략"
    return result


def shadow_execute(cb: Codebase, target_rel: str, new_src: str | None,
                   patch_path: Path | None, impact: dict, timeout: float):
    target_path = cb.root / target_rel
    before = sha256_bytes(target_path.read_bytes())
    shadow = {"ran": False, "syntax": None, "tests": None,
              "original_hash_before": before, "original_hash_after": None,
              "original_intact": None, "ok": False, "error": None,
              "applied": None}
    tmp = Path(tempfile.mkdtemp(prefix="blast-radar-"))
    try:
        shadow_root = tmp / "codebase"
        shutil.copytree(cb.root, shadow_root,
                        ignore=shutil.ignore_patterns(
                            "__pycache__", ".git", ".venv", "venv",
                            "node_modules", "*.pyc", ".pytest_cache"))
        shadow_target = shadow_root / target_rel
        if patch_path is not None:
            try:
                p = subprocess.run(
                    ["patch", "--batch", "-p1", "--input", str(patch_path)],
                    capture_output=True, text=True, timeout=60,
                    cwd=str(shadow_root))
                if p.returncode != 0:
                    shadow["error"] = f"patch 적용 실패: {p.stderr[-500:] or p.stdout[-500:]}"
                    return shadow
                shadow["applied"] = "patch"
                new_src = shadow_target.read_text(encoding="utf-8")
            except FileNotFoundError:
                shadow["error"] = "patch 명령을 찾을 수 없음"
                return shadow
        else:
            shadow_target.write_text(new_src, encoding="utf-8")
            shadow["applied"] = "content"
        shadow["new_src"] = new_src

        shadow["syntax"] = gate_syntax_check(shadow_target, tmp)
        if not shadow["syntax"]["ok"]:
            shadow["tests"] = {"runner": None, "ran": False, "passed": 0,
                               "failed": 0, "ok": False, "details": [],
                               "error": "문법 오류로 테스트 실행 생략"}
            shadow["error"] = f"그림자 문법 오류: {shadow['syntax']['error']}"
            return shadow
        shadow["tests"] = run_shadow_tests(
            shadow_root, impact["related_tests"],
            cb.files[target_rel].module, timeout)
        shadow["ran"] = True
        shadow["ok"] = bool(shadow["tests"]["ok"])
        if not shadow["ok"]:
            shadow["error"] = shadow["tests"].get("error") or "그림자 테스트 실패"
        return shadow
    finally:
        after = sha256_bytes(target_path.read_bytes())
        shadow["original_hash_after"] = after
        shadow["original_intact"] = (after == before)
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ 리포트
def write_reports(report: dict, md_path: Path) -> Path:
    json_path = md_path.with_suffix(".json")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    L = [f"# 블래스트 레이더 리포트 — {report['command']}", "",
         f"- 검사 시각: {report['checked_at']}",
         f"- 코드베이스: `{report['root']}`"]
    scan = report["scan"]
    L += ["", "## 스캔 요약", "",
          f"- 파일 {scan['files_scanned']}개, 모듈 {scan['modules']}개, "
          f"import 간선 {scan['import_edges']}개, 정의 {scan['definitions']}개, "
          f"호출 지점 {scan['call_sites']}개"]
    if scan["parse_errors"]:
        L.append("- 파싱 오류 파일 (스캔은 계속됨):")
        for e in scan["parse_errors"]:
            L.append(f"  - `{e['file']}`: {e['error']}")
    tgt = report.get("target")
    if tgt:
        L += ["", "## 대상", "",
              f"- 파일: `{tgt['file']}` (모듈 `{tgt['module']}`)"]
        if tgt.get("function"):
            L.append(f"- 함수: `{tgt['function']}`")
    imp = report.get("impact")
    if imp:
        L += ["", "## 영향 범위", "",
              f"- 직접 import 파일 ({len(imp['direct_importers'])}): "
              + (", ".join(f"`{x}`" for x in imp["direct_importers"]) or "없음"),
              f"- 전이 import 파일 ({len(imp['transitive_importers'])}), "
              f"최대 깊이 {imp['max_depth']}",
              f"- 영향 파일 전체 ({len(imp['affected_files'])}): "
              + ", ".join(f"`{x}`" for x in imp["affected_files"]),
              f"- 관련 테스트 ({len(imp['related_tests'])}): "
              + (", ".join(f"`{x}`" for x in imp["related_tests"]) or "없음"),
              f"- 테스트 커버리지 비율: {imp['coverage_ratio']}",
              "", "### 호출 지점", ""]
        if imp["call_sites"]:
            for c in imp["call_sites"]:
                L.append(f"- `{c['file']}:{c['lineno']}` {c['caller']} → "
                         f"`{c['callee_raw']}` ({c['confidence']})")
        else:
            L.append("- 확정 호출 지점 없음")
        if imp["possible_call_sites"]:
            L.append("")
            L.append("가능성 있는 호출 지점 (이름 후보 다수):")
            for c in imp["possible_call_sites"]:
                L.append(f"- `{c['file']}:{c['lineno']}` {c['caller']} → "
                         f"`{c['callee_raw']}` 후보: {', '.join(c['candidates'])}")
    risk = report.get("risk")
    if risk:
        L += ["", "## 위험 점수", "",
              f"- **{risk['score']}/100 — {risk['level']}**", "",
              "| 요인 | 점수 |", "|---|---|"]
        for k, v in risk["factors"].items():
            L.append(f"| {k} | {v} |")
    ch = report.get("change")
    if ch:
        L += ["", "## 변경 분석", "",
              f"- 변경 줄 수: {ch['changed_lines']} / 전체 {ch['total_lines']}",
              f"- 문법: {'정상' if ch['syntax_ok'] else '오류 — ' + str(ch['syntax_error'])}",
              f"- 시그니처 변경: {', '.join(ch['signature_changed']) or '없음'}",
              f"- 삭제된 정의: {', '.join(ch['removed_defs']) or '없음'}",
              f"- 추가된 정의: {', '.join(ch['added_defs']) or '없음'}",
              "", "### Diff", "", "```diff", ch["diff"] or "(차이 없음)", "```"]
    sh = report.get("shadow")
    if sh:
        L += ["", "## 그림자 실행", "",
              f"- 판정: **{'PASS' if sh['ok'] else 'FAIL'}**",
              f"- 원본 무결성: {'유지됨' if sh['original_intact'] else '훼손됨!'} "
              f"(해시 {str(sh['original_hash_before'])[:12]}… → "
              f"{str(sh['original_hash_after'])[:12]}…)"]
        if sh.get("syntax"):
            L.append(f"- 문법 검사 ({sh['syntax']['via']}): "
                     f"{'정상' if sh['syntax']['ok'] else '오류 — ' + str(sh['syntax']['error'])}")
        t = sh.get("tests") or {}
        L.append(f"- 테스트 러너: {t.get('runner')}, 통과 {t.get('passed', 0)}, "
                 f"실패 {t.get('failed', 0)}")
        for d in t.get("details", []):
            mark = "✅" if d["ok"] else "❌"
            L.append(f"  - {mark} `{d['test']}`"
                     + (f" — {d['error']}" if d.get("error") else ""))
            if not d["ok"] and d.get("stderr_tail", "").strip():
                L.append(f"    - stderr 끝부분: `{d['stderr_tail'].strip()[-300:]}`")
        if t.get("smoke_import"):
            si = t["smoke_import"]
            L.append(f"- 스모크 import `{si['module']}`: "
                     f"{'정상' if si['ok'] else '실패'}")
        if sh.get("error"):
            L.append(f"- 오류: {sh['error']}")
    md_path.write_text("\n".join(L) + "\n", encoding="utf-8")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    return json_path


# ------------------------------------------------------------------ CLI
def resolve_target(cb: Codebase, target_arg: str):
    p = Path(target_arg)
    if p.is_absolute():
        rel = rel_posix(cb.root, p)
    else:
        rel = p.as_posix()
        # 루트 기준 상대가 아니면 cwd 기준 해석 시도
        if rel not in cb.files and (Path.cwd() / p).exists():
            rel = rel_posix(cb.root, Path.cwd() / p)
    return rel if rel in cb.files else None


def load_new_src(cb: Codebase, target_rel: str, args):
    """(new_src|None, patch_path|None, error|None) 반환."""
    if getattr(args, "patch_file", None):
        pp = Path(args.patch_file)
        if not pp.is_file():
            return None, None, f"패치 파일이 없음: {args.patch_file}"
        return None, pp.resolve(), None
    if getattr(args, "change_file", None):
        cp = Path(args.change_file)
        if not cp.is_file():
            return None, None, f"변경 파일이 없음: {args.change_file}"
        return cp.read_text(encoding="utf-8"), None, None
    if getattr(args, "replace", None):
        old_s, new_s = args.replace
        src = (cb.root / target_rel).read_text(encoding="utf-8")
        if old_s not in src:
            return None, None, f"교체할 문자열을 대상 파일에서 찾을 수 없음: {old_s!r}"
        return src.replace(old_s, new_s), None, None
    return None, None, None


def main() -> int:
    ap = argparse.ArgumentParser(
        description="블래스트 레이더: 변경 영향 분석 + 그림자 실행")
    sub = ap.add_subparsers(dest="command", required=True)

    def common(p):
        p.add_argument("--root", required=True, help="코드베이스 루트 디렉터리")
        p.add_argument("--report", default="blast_radar_report.md",
                       help="Markdown 리포트 경로 (같은 이름의 .json도 생성)")

    p_scan = sub.add_parser("scan", help="import/호출 그래프 구축 및 요약")
    common(p_scan)

    for name, helptext in (("analyze", "영향 범위와 위험 점수 계산"),
                           ("shadow", "영향 분석 + 그림자 실행 + diff 리포트")):
        p = sub.add_parser(name, help=helptext)
        common(p)
        p.add_argument("--target", required=True,
                       help="대상 파일 (루트 기준 상대 경로)")
        p.add_argument("--function", default=None,
                       help="대상 함수/메서드 qualname (예: add, Engine.ignite)")
        p.add_argument("--change-file", default=None,
                       help="변경 후 전체 내용이 담긴 파일")
        p.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"),
                       default=None, help="대상 파일에서 OLD를 NEW로 교체")
        p.add_argument("--patch-file", default=None,
                       help="unified diff 패치 파일 (shadow 전용)")
        p.add_argument("--timeout", type=float, default=60.0,
                       help="그림자 테스트 타임아웃 초 (기본 60)")
        p.add_argument("--fail-on-risk", default=None, choices=RISK_LEVELS,
                       help="위험 등급이 이 수준 이상이면 종료 코드 1")

    args = ap.parse_args()
    root = Path(args.root)
    if not root.is_dir():
        print(f"[blast-radar] 오류: 루트 디렉터리가 없음: {args.root}",
              file=sys.stderr)
        return 2
    cb = Codebase(root).scan()

    report = {"tool": "blast_radar.py", "command": args.command,
              "checked_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"),
              "root": str(cb.root), "scan": cb.summary(),
              "target": None, "impact": None, "risk": None,
              "change": None, "shadow": None, "error": None}

    if args.command == "scan":
        json_path = write_reports(report, Path(args.report))
        s = report["scan"]
        print(f"[blast-radar] scan 완료 — 파일 {s['files_scanned']}개, "
              f"import 간선 {s['import_edges']}개, 정의 {s['definitions']}개, "
              f"호출 지점 {s['call_sites']}개, 파싱 오류 {len(s['parse_errors'])}개")
        print(f"[blast-radar] 리포트: {args.report} / {json_path}")
        return 0

    target_rel = resolve_target(cb, args.target)
    if target_rel is None:
        print(f"[blast-radar] 오류: 대상 파일을 코드베이스에서 찾을 수 없음: "
              f"{args.target}", file=sys.stderr)
        return 2
    info = cb.files[target_rel]
    if info.parse_error:
        print(f"[blast-radar] 오류: 대상 파일에 파싱 오류가 있어 분석 불가: "
              f"{target_rel} — {info.parse_error}", file=sys.stderr)
        return 2
    if args.function:
        quals = [d["qualname"] for d in info.defs]
        if args.function not in quals:
            print(f"[blast-radar] 오류: 대상 함수를 찾을 수 없음: "
                  f"{args.function} (파일 내 정의: {', '.join(quals) or '없음'})",
                  file=sys.stderr)
            return 2
    report["target"] = {"file": target_rel, "module": info.module,
                        "function": args.function}

    impact = analyze_impact(cb, target_rel, args.function)
    report["impact"] = impact

    new_src, patch_path, err = load_new_src(cb, target_rel, args)
    if err:
        print(f"[blast-radar] 오류: {err}", file=sys.stderr)
        return 2
    if args.command == "shadow" and new_src is None and patch_path is None:
        print("[blast-radar] 오류: shadow에는 --change-file, --replace, "
              "--patch-file 중 하나가 필요함", file=sys.stderr)
        return 2

    change = None
    if new_src is not None:
        old_src = (cb.root / target_rel).read_text(encoding="utf-8")
        change = change_analysis(old_src, new_src)
        report["change"] = change
    report["risk"] = risk_score(impact, change)

    exit_code = 0
    if args.command == "shadow":
        shadow = shadow_execute(cb, target_rel, new_src, patch_path,
                                impact, args.timeout)
        if patch_path is not None and shadow.get("new_src") is not None:
            old_src = (cb.root / target_rel).read_text(encoding="utf-8")
            change = change_analysis(old_src, shadow["new_src"])
            report["change"] = change
            report["risk"] = risk_score(impact, change)
        shadow.pop("new_src", None)
        report["shadow"] = shadow
        if not shadow["ok"]:
            exit_code = 1

    if args.fail_on_risk:
        if RISK_LEVELS.index(report["risk"]["level"]) >= RISK_LEVELS.index(args.fail_on_risk):
            exit_code = 1

    json_path = write_reports(report, Path(args.report))
    risk = report["risk"]
    print(f"[blast-radar] {args.command} — 대상 {target_rel}"
          + (f":{args.function}" if args.function else "")
          + f", 영향 파일 {len(impact['affected_files'])}개, "
          f"호출 지점 {len(impact['call_sites'])}개"
          f"(+가능성 {len(impact['possible_call_sites'])}개), "
          f"관련 테스트 {len(impact['related_tests'])}개, "
          f"위험 {risk['score']}/100 {risk['level']}")
    if report["shadow"] is not None:
        sh = report["shadow"]
        print(f"[blast-radar] 그림자 실행: {'PASS' if sh['ok'] else 'FAIL'} — "
              f"원본 무결성 {'유지' if sh['original_intact'] else '훼손'}")
        if sh.get("error"):
            print(f"  {sh['error']}")
    print(f"[blast-radar] 리포트: {args.report} / {json_path}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
