#!/usr/bin/env python3
"""
test_composite.py — 임무 그래프 예보관 강화 검수 (복합 검사)

테스트 변수 10가지를 하나의 복합 문제(샘플 파이프라인 임무 + 변형 입력들)로
묶어 한 번에 전부 검증한다. 하나라도 실패하면 전체 불합격이며,
기능을 강화한 뒤 이 파일을 처음부터 다시 실행해 전부 통과해야 완료다.

변수 목록:
  V1  CPM 정확성 — 다이아몬드 DAG의 makespan·ES/EF/LS/LF·slack·임계경로
  V2  사이클 탐지 — 의존성 순환 시 종료 코드 1 + 사이클 경로 표시
  V3  없는 의존성 참조 거부
  V4  중복 작업 ID 거부
  V5  잘못된 duration 거부 (음수·문자열)
  V6  병목 예보 — fan-out, 자원 경합(같은 담당 시간 겹침), 임계 수렴점
  V7  실패 주입 영향 분류 — 직접/간접/무영향 정확 분류
  V8  복구 플레이북 — 대체 경로 재계산, 재시도·우회·에스컬레이션 생성
  V9  HTML 리포트 — 외부 CDN 없음, SVG 노드 수 일치, 임계 강조, HTML 이스케이프
  V10 YAML 입력 + 연동 변환(from-agenda/from-gate) + JSON 출력 스키마

실행: python3 test_composite.py   (전부 통과 시 종료 코드 0)
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
CLI = BASE / "mission_graph.py"
SAMPLE = BASE / "sample_mission.json"

results = []


def check(var, name, ok, detail=""):
    results.append((var, name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {var} {name}" + (f" — {detail}" if detail else ""))


def run_cli(*argv):
    p = subprocess.run([sys.executable, str(CLI), *argv],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, p.stderr


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="mission-graph-test-"))

    # ---- V1: CPM 정확성 (샘플: makespan 17, 임계 survey→design→impl_a→test→report)
    out_json = tmp / "analyze.json"
    rc, so, se = run_cli("analyze", str(SAMPLE), "--json", str(out_json))
    data = json.loads(out_json.read_text(encoding="utf-8")) if out_json.exists() else {}
    tasks = {t["id"]: t for t in data.get("tasks", [])}
    v1 = (rc == 0
          and data.get("makespan_hours") == 17
          and data.get("critical_path") == ["survey", "design", "impl_a", "test", "report"]
          and tasks.get("impl_a", {}).get("es") == 7 and tasks.get("impl_a", {}).get("ef") == 13
          and tasks.get("impl_b", {}).get("slack") == 2
          and tasks.get("docs", {}).get("slack") == 7
          and tasks.get("design_fast", {}).get("critical") is False
          and tasks.get("test", {}).get("ls") == 13 and tasks.get("test", {}).get("lf") == 16)
    check("V1", "CPM 정확성 (makespan/임계경로/ES·EF·LS·LF·slack)", v1,
          f"makespan={data.get('makespan_hours')}, path={data.get('critical_path')}")

    # ---- V2: 사이클 탐지
    cyc = write_json(tmp / "cycle.json", {"tasks": [
        {"id": "a", "title": "A", "duration": 1, "depends_on": ["c"]},
        {"id": "b", "title": "B", "duration": 1, "depends_on": ["a"]},
        {"id": "c", "title": "C", "duration": 1, "depends_on": ["b"]},
    ]})
    rc, so, se = run_cli("analyze", cyc)
    check("V2", "사이클 탐지 (종료 1 + 경로 표시)",
          rc == 1 and "사이클" in se and "→" in se, se.strip()[:80])

    # ---- V3: 없는 의존성 참조
    bad = write_json(tmp / "baddep.json", {"tasks": [
        {"id": "a", "title": "A", "duration": 1, "depends_on": ["ghost"]}]})
    rc, so, se = run_cli("analyze", bad)
    check("V3", "존재하지 않는 의존성 참조 거부", rc == 1 and "ghost" in se, se.strip()[:80])

    # ---- V4: 중복 ID
    dup = write_json(tmp / "dup.json", {"tasks": [
        {"id": "a", "title": "A", "duration": 1},
        {"id": "a", "title": "A2", "duration": 2}]})
    rc, so, se = run_cli("analyze", dup)
    check("V4", "중복 작업 ID 거부", rc == 1 and "중복" in se, se.strip()[:80])

    # ---- V5: 잘못된 duration (음수 + 문자열)
    neg = write_json(tmp / "neg.json", {"tasks": [{"id": "a", "title": "A", "duration": -1}]})
    rc1, _, se1 = run_cli("analyze", neg)
    s = write_json(tmp / "str.json", {"tasks": [{"id": "a", "title": "A", "duration": "3"}]})
    rc2, _, se2 = run_cli("analyze", s)
    check("V5", "잘못된 duration 거부 (음수·문자열)",
          rc1 == 1 and rc2 == 1 and "duration" in se1 and "duration" in se2,
          f"음수 rc={rc1}, 문자열 rc={rc2}")

    # ---- V6: 병목 예보
    kinds = {(b["kind"], b["task"]) for b in data.get("bottlenecks", [])}
    contention = [b for b in data.get("bottlenecks", []) if b["kind"] == "resource_contention"]
    v6 = (("fan_out", "design") in kinds
          and ("convergence", "test") in kinds
          and any(set(b.get("pair", [])) == {"impl_a", "impl_b"} and b.get("resource") == "타오"
                  for b in contention)
          and any(b["kind"] == "critical_path" for b in data.get("bottlenecks", [])))
    check("V6", "병목 예보 (fan-out·수렴점·자원 경합·임계경로)", v6, f"탐지 {len(data.get('bottlenecks', []))}건")

    # ---- V7: 실패 주입 영향 분류 (design 실패)
    fc_json = tmp / "forecast.json"
    rc, so, se = run_cli("forecast", str(SAMPLE), "--fail", "design", "--json", str(fc_json))
    fc = json.loads(fc_json.read_text(encoding="utf-8")).get("forecast", {}) if fc_json.exists() else {}
    v7 = (rc == 0
          and set(fc.get("direct_impact", [])) == {"impl_a", "impl_b", "docs"}
          and set(fc.get("indirect_impact", [])) == {"test", "report"}
          and set(fc.get("unaffected", [])) == {"survey", "design_fast"}
          and fc.get("on_critical_path") is True)
    check("V7", "실패 영향 분류 (직접/간접/무영향)", v7,
          f"직접={fc.get('direct_impact')}, 간접={fc.get('indirect_impact')}")

    # ---- V8: 복구 플레이북 (대체 design_fast → makespan 15, delta -2)
    pb = {p["strategy"]: p for p in fc.get("playbook", [])}
    alt = pb.get("alternative", {})
    v8 = (set(pb) >= {"retry", "alternative", "bypass", "escalate"}
          and alt.get("scenario_makespan") == 15
          and alt.get("added_hours") == -2
          and pb.get("retry", {}).get("added_hours") == 4)
    check("V8", "복구 플레이북 (대체 재계산·재시도·우회·에스컬레이션)", v8,
          f"대체 시나리오 makespan={alt.get('scenario_makespan')}")

    # ---- V9: HTML 리포트 (CDN 없음·노드 수·임계 강조·이스케이프)
    evil = write_json(tmp / "evil.json", {"mission": {"title": "이스케이프 테스트"}, "tasks": [
        {"id": "x", "title": "<script>alert(1)</script>", "duration": 2},
        {"id": "y", "title": "후행 작업", "duration": 1, "depends_on": ["x"]}]})
    html_path = tmp / "report.html"
    rc, so, se = run_cli("forecast", str(SAMPLE), "--fail", "design", "--html", str(html_path))
    html_text = html_path.read_text(encoding="utf-8") if html_path.exists() else ""
    evil_html = tmp / "evil.html"
    rc2, _, _ = run_cli("analyze", evil, "--html", str(evil_html))
    evil_text = evil_html.read_text(encoding="utf-8") if evil_html.exists() else ""
    v9 = (rc == 0 and rc2 == 0
          and "<link" not in html_text and 'src="http' not in html_text and 'href="http' not in html_text
          and html_text.count("data-task=") == 8
          and 'class="node critical"' in html_text and 'class="node failed"' in html_text
          and "&lt;script&gt;" in evil_text and "<script>" not in evil_text)
    check("V9", "HTML 리포트 (CDN 없음·SVG 노드·임계/실패 강조·이스케이프)", v9,
          f"노드 {html_text.count('data-task=')}개")

    # ---- V10: YAML 입력 + 연동 변환 + JSON 스키마
    yaml_path = tmp / "mission.yaml"
    yaml_path.write_text(
        "mission:\n  title: YAML 테스트\ntasks:\n"
        "  - id: a\n    title: 작업 A\n    duration: 2\n"
        "  - id: b\n    title: 작업 B\n    duration: 3\n    depends_on: [a]\n",
        encoding="utf-8")
    y_json = tmp / "yaml.json"
    rc_y, _, _ = run_cli("analyze", str(yaml_path), "--json", str(y_json))
    y_data = json.loads(y_json.read_text(encoding="utf-8")) if y_json.exists() else {}

    agenda = write_json(tmp / "agenda.json", {"next_id": 3, "items": [
        {"id": 1, "title": "안건 하나", "status": "pending", "priority": "high", "owner": "루안"},
        {"id": 2, "title": "끝난 안건", "status": "done", "priority": "low", "owner": "루카"}]})
    conv = tmp / "from_agenda.json"
    rc_a, _, _ = run_cli("from-agenda", agenda, "--out", str(conv))
    rc_a2, _, _ = run_cli("analyze", str(conv)) if conv.exists() else (1, "", "")
    conv_tasks = json.loads(conv.read_text(encoding="utf-8")).get("tasks", []) if conv.exists() else []

    gate = write_json(tmp / "missions.json", {"next_id": 2, "missions": [
        {"id": 1, "type": "code", "title": "테스트 임무", "owner": "타오", "checklist": [
            {"item_id": "code_run", "name": "실제 실행 테스트", "passed": True, "checked_by": "렌"},
            {"item_id": "code_luca", "name": "루카 최종 검수", "passed": False, "checked_by": ""}]}]})
    conv_g = tmp / "from_gate.json"
    rc_g, _, _ = run_cli("from-gate", gate, "--mission-id", "1", "--out", str(conv_g))
    gate_tasks = json.loads(conv_g.read_text(encoding="utf-8")).get("tasks", []) if conv_g.exists() else []

    schema_ok = all(k in data for k in ("makespan_hours", "critical_path", "tasks", "bottlenecks"))
    v10 = (rc_y == 0 and y_data.get("makespan_hours") == 5
           and rc_a == 0 and rc_a2 == 0 and len(conv_tasks) == 1 and conv_tasks[0]["id"] == "agenda-1"
           and rc_g == 0 and len(gate_tasks) == 2
           and gate_tasks[1]["depends_on"] == ["gate-code_run"]
           and schema_ok)
    check("V10", "YAML 입력 + agenda/gate 연동 변환 + JSON 스키마", v10,
          f"YAML makespan={y_data.get('makespan_hours')}, agenda 작업 {len(conv_tasks)}개, gate 작업 {len(gate_tasks)}개")

    passed = sum(1 for _, _, ok, _ in results if ok)
    print(f"\n복합 검사 결과: {passed}/{len(results)} 통과")
    if passed == len(results):
        print("전 변수 통과 — 강화 검수 완료")
        return 0
    print("불합격 — 기능을 강화한 뒤 전체 재검사하라")
    return 1


if __name__ == "__main__":
    sys.exit(main())
