#!/usr/bin/env python3
"""
mission_graph.py — 루루 크루 운영·지원부 「임무 그래프 예보관」

임무 정의 파일(JSON/YAML)의 작업 목록·의존성·예상 소요 시간을 DAG로 모델링해
임계경로(CPM)를 계산하고, 병목을 예보하며, 가상 실패 주입 시 영향 범위와
복구 플레이북을 생성한다. 결과는 텍스트/JSON/단일 HTML(SVG) 리포트로 출력한다.

사용 예:
  python3 mission_graph.py analyze sample_mission.json
  python3 mission_graph.py analyze sample_mission.json --html report.html --json result.json
  python3 mission_graph.py forecast sample_mission.json --fail design
  python3 mission_graph.py forecast sample_mission.json --fail design --html forecast.html
  python3 mission_graph.py from-agenda ../data/agenda.json --out mission.json
  python3 mission_graph.py from-gate ../data/missions.json --mission-id 1 --out mission.json

임무 정의 형식 (JSON/YAML):
  {
    "mission": {"title": "임무 제목"},
    "tasks": [
      {"id": "design", "title": "설계", "duration": 4,
       "depends_on": [], "owner": "카이", "resource": "설계석",
       "type": "code", "retryable": true, "alternatives": ["design_alt"]}
    ]
  }
  - duration: 예상 소요 시간(시간 단위, 0 이상 숫자. 0은 마일스톤)
  - depends_on: 선행 작업 id 목록
  - owner/resource: 자원 경합 탐지에 사용 (resource 없으면 owner 사용)
  - type: mission_gate.py의 임무 유형(image/code/records/info/music/ops) — 복구 플레이북의 재검수 제안에 사용
  - alternatives: 이 작업 실패 시 대체할 수 있는 작업 id 목록

종료 코드:
  0 = 성공
  1 = 실패 (파일 오류, 검증 실패, 사이클, 작업 없음 등)
  2 = 사용법 오류 (argparse 기본값)
"""
import argparse
import html as html_mod
import json
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
EPS = 1e-9
GATE_TYPES = ["image", "code", "records", "info", "music", "ops"]


def now_iso() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


class MissionError(Exception):
    pass


# ---------------------------------------------------------------- 입력/검증

def load_mission_file(path: Path) -> dict:
    if not path.exists():
        raise MissionError(f"임무 정의 파일을 찾을 수 없습니다: {path}")
    text = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError:
            raise MissionError("YAML 입력을 읽으려면 PyYAML이 필요합니다 (pip install pyyaml).")
        try:
            data = yaml.safe_load(text)
        except Exception as e:
            raise MissionError(f"YAML 파싱 실패: {path} ({e})")
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise MissionError(f"JSON 파싱 실패: {path} ({e})")
    return normalize_mission(data)


def normalize_mission(data) -> dict:
    """입력을 {mission:{title}, tasks:[...]} 형태로 정규화하고 검증한다."""
    if isinstance(data, list):
        data = {"mission": {"title": "(제목 없음)"}, "tasks": data}
    if not isinstance(data, dict):
        raise MissionError("임무 정의의 최상위 값은 객체여야 합니다.")
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise MissionError("tasks가 비어 있거나 리스트가 아닙니다. 최소 1개 작업이 필요합니다.")
    mission = data.get("mission") or {}
    if not isinstance(mission, dict):
        raise MissionError("mission 필드는 객체여야 합니다.")
    title = mission.get("title") or data.get("title") or "(제목 없음)"
    if not isinstance(title, str):
        raise MissionError("임무 제목(title)은 문자열이어야 합니다.")

    norm = []
    seen = set()
    for idx, t in enumerate(tasks):
        if not isinstance(t, dict):
            raise MissionError(f"tasks[{idx}]가 객체가 아닙니다.")
        tid = t.get("id")
        if not isinstance(tid, str) or not tid.strip():
            raise MissionError(f"tasks[{idx}]의 id가 비어 있거나 문자열이 아닙니다.")
        tid = tid.strip()
        if tid in seen:
            raise MissionError(f"작업 ID가 중복됩니다: {tid}")
        seen.add(tid)
        ttitle = t.get("title") or tid
        if not isinstance(ttitle, str):
            raise MissionError(f"작업 {tid}의 title이 문자열이 아닙니다.")
        dur = t.get("duration", 0)
        if isinstance(dur, bool) or not isinstance(dur, (int, float)):
            raise MissionError(f"작업 {tid}의 duration이 숫자가 아닙니다: {dur!r}")
        if dur < 0:
            raise MissionError(f"작업 {tid}의 duration이 음수입니다: {dur}")
        deps = t.get("depends_on") or []
        if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
            raise MissionError(f"작업 {tid}의 depends_on이 문자열 리스트가 아닙니다.")
        deps = [d.strip() for d in deps]
        if tid in deps:
            raise MissionError(f"작업 {tid}가 자기 자신에 의존합니다.")
        if len(deps) != len(set(deps)):
            raise MissionError(f"작업 {tid}의 depends_on에 중복이 있습니다.")
        owner = t.get("owner") or ""
        resource = t.get("resource") or owner
        for fname, val in (("owner", owner), ("resource", resource)):
            if not isinstance(val, str):
                raise MissionError(f"작업 {tid}의 {fname}가 문자열이 아닙니다.")
        ttype = t.get("type") or ""
        if ttype and ttype not in GATE_TYPES:
            raise MissionError(f"작업 {tid}의 type 값 오류: {ttype!r} (허용: {', '.join(GATE_TYPES)})")
        retryable = t.get("retryable", True)
        if not isinstance(retryable, bool):
            raise MissionError(f"작업 {tid}의 retryable이 불리언이 아닙니다.")
        alts = t.get("alternatives") or []
        if not isinstance(alts, list) or not all(isinstance(a, str) for a in alts):
            raise MissionError(f"작업 {tid}의 alternatives가 문자열 리스트가 아닙니다.")
        norm.append({
            "id": tid, "title": ttitle, "duration": float(dur),
            "depends_on": deps, "owner": owner, "resource": resource,
            "type": ttype, "retryable": retryable,
            "alternatives": [a.strip() for a in alts],
        })
    ids = {t["id"] for t in norm}
    for t in norm:
        for d in t["depends_on"]:
            if d not in ids:
                raise MissionError(f"작업 {t['id']}가 존재하지 않는 작업 {d!r}에 의존합니다.")
        for a in t["alternatives"]:
            if a not in ids:
                raise MissionError(f"작업 {t['id']}의 대체 작업 {a!r}가 존재하지 않습니다.")
            if a == t["id"]:
                raise MissionError(f"작업 {t['id']}의 대체 작업이 자기 자신입니다.")
    return {"mission": {"title": title}, "tasks": norm}


# ---------------------------------------------------------------- 그래프/CPM

def build_graph(tasks):
    """(preds, succs) 인접 맵을 만든다."""
    preds = {t["id"]: list(t["depends_on"]) for t in tasks}
    succs = defaultdict(list)
    for t in tasks:
        for d in t["depends_on"]:
            succs[d].append(t["id"])
    for t in tasks:
        succs.setdefault(t["id"], [])
    return preds, dict(succs)


def find_cycle(preds, succs):
    """DFS로 사이클 경로를 찾아 반환한다. 없으면 None."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in preds}
    stack = []

    def dfs(u):
        color[u] = GRAY
        stack.append(u)
        for v in succs.get(u, []):
            if color[v] == GRAY:
                i = stack.index(v)
                return stack[i:] + [v]
            if color[v] == WHITE:
                r = dfs(v)
                if r:
                    return r
        stack.pop()
        color[u] = BLACK
        return None

    for n in preds:
        if color[n] == WHITE:
            r = dfs(n)
            if r:
                return r
    return None


def topo_sort(preds, succs):
    indeg = {n: len(preds[n]) for n in preds}
    q = deque(sorted([n for n, d in indeg.items() if d == 0]))
    order = []
    while q:
        u = q.popleft()
        order.append(u)
        for v in succs.get(u, []):
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    if len(order) != len(preds):
        cycle = find_cycle(preds, succs)
        detail = " → ".join(cycle) if cycle else "(경로 미상)"
        raise MissionError(f"의존성 사이클이 감지됐습니다: {detail}")
    return order


def compute_cpm(tasks):
    """CPM 전진/후진 패스로 ES/EF/LS/LF/slack/임계 여부를 계산한다."""
    by_id = {t["id"]: t for t in tasks}
    preds, succs = build_graph(tasks)
    order = topo_sort(preds, succs)
    es, ef = {}, {}
    for u in order:
        es[u] = max((ef[p] for p in preds[u]), default=0.0)
        ef[u] = es[u] + by_id[u]["duration"]
    makespan = max(ef.values()) if ef else 0.0
    lf, ls = {}, {}
    for u in reversed(order):
        lf[u] = min((ls[s] for s in succs[u]), default=makespan)
        ls[u] = lf[u] - by_id[u]["duration"]
    slack = {u: ls[u] - es[u] for u in order}
    critical = {u: abs(slack[u]) <= EPS for u in order}
    # 임계경로: 종료 작업에서 임계 선행을 거슬러 올라간다
    crit_path = []
    ends = [u for u in order if critical[u] and abs(ef[u] - makespan) <= EPS]
    if ends:
        cur = ends[0]
        chain = [cur]
        while True:
            cand = [p for p in preds[cur] if critical[p] and abs(ef[p] - es[cur]) <= EPS]
            if not cand:
                break
            cur = cand[0]
            chain.append(cur)
        crit_path = list(reversed(chain))
    # 레이어(시각화용): 선행 기준 최장 깊이
    layer = {}
    for u in order:
        layer[u] = max((layer[p] + 1 for p in preds[u]), default=0)
    # 후손 수 (영향 범위 크기)
    descendants = {}
    for u in reversed(order):
        s = set()
        for v in succs[u]:
            s.add(v)
            s |= descendants[v]
        descendants[u] = s
    return {
        "by_id": by_id, "preds": preds, "succs": succs, "order": order,
        "es": es, "ef": ef, "ls": ls, "lf": lf, "slack": slack,
        "critical": critical, "makespan": makespan,
        "critical_path": crit_path, "layer": layer,
        "descendants": descendants,
    }


def fmt_num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else f"{x:g}"


# ---------------------------------------------------------------- 병목 예보

def forecast_bottlenecks(cpm, fanout_threshold=3, near_critical_ratio=0.2):
    by_id, preds, succs = cpm["by_id"], cpm["preds"], cpm["succs"]
    es, ef, slack, critical = cpm["es"], cpm["ef"], cpm["slack"], cpm["critical"]
    makespan = cpm["makespan"]
    findings = []

    crit_tasks = [u for u in cpm["order"] if critical[u]]
    if crit_tasks:
        longest = max(crit_tasks, key=lambda u: by_id[u]["duration"])
        findings.append({
            "kind": "critical_path",
            "task": longest,
            "detail": (f"임계경로 작업 {len(crit_tasks)}개가 전체 기간({fmt_num(makespan)}h)을 결정한다. "
                       f"그중 최장 작업은 {longest}({by_id[longest]['title']}, {fmt_num(by_id[longest]['duration'])}h)로, "
                       f"이 작업이 늦어지면 임무 전체가 같은 만큼 늦어진다."),
        })
    for u in cpm["order"]:
        out_deg = len(succs[u])
        if out_deg >= fanout_threshold:
            findings.append({
                "kind": "fan_out",
                "task": u,
                "detail": (f"{u}({by_id[u]['title']})의 fan-out이 {out_deg}로 크다. "
                           f"후행 작업 {len(cpm['descendants'][u])}개가 이 작업에 매달려 있어 단일 실패 지점(SPOF) 후보다."),
            })
        if len(preds[u]) >= 2 and critical[u]:
            findings.append({
                "kind": "convergence",
                "task": u,
                "detail": (f"{u}({by_id[u]['title']})는 선행 작업 {len(preds[u])}개가 합류하는 임계 수렴점이다. "
                           f"선행 중 하나만 늦어도 이 작업이 밀린다."),
            })
        if not critical[u] and makespan > 0 and slack[u] <= near_critical_ratio * makespan:
            findings.append({
                "kind": "near_critical",
                "task": u,
                "detail": (f"{u}({by_id[u]['title']})의 여유(slack)가 {fmt_num(slack[u])}h로 작다(준임계). "
                           f"조금만 지연돼도 임계경로에 합류한다."),
            })
    # 자원 경합: 같은 자원을 쓰는 작업들의 [ES, EF) 구간 겹침
    by_resource = defaultdict(list)
    for u in cpm["order"]:
        r = by_id[u]["resource"]
        if r:
            by_resource[r].append(u)
    for r, us in sorted(by_resource.items()):
        for i in range(len(us)):
            for j in range(i + 1, len(us)):
                a, b = us[i], us[j]
                if by_id[a]["duration"] == 0 or by_id[b]["duration"] == 0:
                    continue
                if es[a] < ef[b] - EPS and es[b] < ef[a] - EPS:
                    overlap = min(ef[a], ef[b]) - max(es[a], es[b])
                    findings.append({
                        "kind": "resource_contention",
                        "task": a,
                        "detail": (f"자원 '{r}' 경합: {a}({by_id[a]['title']}, {fmt_num(es[a])}~{fmt_num(ef[a])}h)와 "
                                   f"{b}({by_id[b]['title']}, {fmt_num(es[b])}~{fmt_num(ef[b])}h)가 "
                                   f"{fmt_num(overlap)}h 겹친다. 동시 수행이 불가능하면 일정이 밀린다."),
                        "pair": [a, b], "resource": r,
                    })
    return findings


# ---------------------------------------------------------------- 실패 주입

def inject_failure(tasks, cpm, failed_id):
    by_id, preds, succs = cpm["by_id"], cpm["preds"], cpm["succs"]
    if failed_id not in by_id:
        raise MissionError(f"실패 주입 대상 작업 {failed_id!r}를 찾을 수 없습니다.")
    direct = list(succs[failed_id])
    all_desc = cpm["descendants"][failed_id]
    indirect = sorted(all_desc - set(direct), key=lambda u: cpm["order"].index(u))
    direct = sorted(direct, key=lambda u: cpm["order"].index(u))
    blocked = {failed_id} | all_desc
    unaffected = [u for u in cpm["order"] if u not in blocked]

    # 실패 후에도 완주 가능한 부분 그래프의 makespan
    remaining = [by_id[u] for u in unaffected]
    rem_makespan = None
    if remaining:
        rem_tasks = []
        for t in remaining:
            nt = dict(t)
            nt["depends_on"] = [d for d in t["depends_on"] if d in set(unaffected)]
            rem_tasks.append(nt)
        rem_makespan = compute_cpm(rem_tasks)["makespan"]

    playbook = []
    ft = by_id[failed_id]
    # 1) 재시도
    if ft["retryable"]:
        playbook.append({
            "strategy": "retry",
            "title": f"{failed_id} 재시도",
            "detail": (f"{failed_id}({ft['title']})를 재실행한다. 1회 재시도 시 추가 소요 약 "
                       f"{fmt_num(ft['duration'])}h"
                       + ("이며 임계경로 작업이라 임무 전체가 그만큼 늦어진다." if cpm["critical"][failed_id]
                          else f"이며 여유 {fmt_num(cpm['slack'][failed_id])}h 안에서 흡수 가능할 수 있다.")
                       + " 재시도 전 실패 원인(입력·환경·담당)을 먼저 확인하라."),
            "added_hours": ft["duration"],
        })
    else:
        playbook.append({
            "strategy": "retry",
            "title": f"{failed_id} 재시도 불가",
            "detail": f"{failed_id}({ft['title']})는 retryable=false로 표시돼 재시도가 허용되지 않는다. 대체·우회 전략을 써라.",
            "added_hours": None,
        })
    # 2) 대체 경로
    for alt in ft["alternatives"]:
        if alt in blocked:
            playbook.append({
                "strategy": "alternative",
                "title": f"대체 작업 {alt} 사용 불가",
                "detail": f"대체 후보 {alt}도 이번 실패의 영향권 안에 있어 쓸 수 없다.",
                "added_hours": None,
            })
            continue
        # 대체 시나리오: 실패 작업을 alt로 치환해 CPM 재계산
        scen = []
        for t in tasks:
            if t["id"] == failed_id:
                continue
            nt = dict(t)
            nt["depends_on"] = [alt if d == failed_id else d for d in t["depends_on"]]
            if t["id"] == alt:
                nt["depends_on"] = sorted(set(nt["depends_on"]) | set(preds[failed_id]) - {alt})
            scen.append(nt)
        try:
            scen_cpm = compute_cpm(scen)
            delta = scen_cpm["makespan"] - cpm["makespan"]
            playbook.append({
                "strategy": "alternative",
                "title": f"대체 작업 {alt}로 우회",
                "detail": (f"{failed_id}의 후행 작업을 대체 작업 {alt}({by_id[alt]['title']})에 연결한다. "
                           f"재계산된 전체 기간 {fmt_num(scen_cpm['makespan'])}h "
                           f"(기존 {fmt_num(cpm['makespan'])}h 대비 {fmt_num(delta)}h 변화)."),
                "added_hours": delta,
                "scenario_makespan": scen_cpm["makespan"],
            })
        except MissionError as e:
            playbook.append({
                "strategy": "alternative",
                "title": f"대체 작업 {alt} 적용 불가",
                "detail": f"대체 시나리오 구성 실패: {e}",
                "added_hours": None,
            })
    if not ft["alternatives"]:
        playbook.append({
            "strategy": "alternative",
            "title": "대체 경로 없음",
            "detail": f"{failed_id}에 등록된 대체 작업이 없다. alternatives 필드에 대체 작업을 미리 지정해 두면 예보가 정확해진다.",
            "added_hours": None,
        })
    # 3) 우회 (부분 진행)
    for s in direct:
        others = [p for p in preds[s] if p != failed_id]
        if others:
            playbook.append({
                "strategy": "bypass",
                "title": f"{s} 부분 우회",
                "detail": (f"{s}({by_id[s]['title']})는 {failed_id} 외 선행 {', '.join(others)}가 있어, "
                           f"{failed_id}의 산출물 없이 착수 가능한 부분부터 먼저 진행할 수 있다. "
                           f"단, {failed_id} 산출물이 필요한 부분은 복구 후 결합해야 한다."),
                "added_hours": None,
            })
    if direct and all(len(preds[s]) == 1 for s in direct):
        playbook.append({
            "strategy": "bypass",
            "title": "우회 불가 — 직렬 구간",
            "detail": (f"직접 후행 작업({', '.join(direct)})이 모두 {failed_id}에만 의존하는 직렬 구간이라 우회할 수 없다. "
                       f"{failed_id} 복구가 최우선이다."),
            "added_hours": None,
        })
    # 4) 에스컬레이션 / 재검수
    sev = "높음" if (cpm["critical"][failed_id] and len(all_desc) >= 2) else ("보통" if all_desc else "낮음")
    esc = (f"심각도 {sev}: 영향 작업 {len(all_desc)}개"
           + ("(임계경로 작업)" if cpm["critical"][failed_id] else "")
           + ". 부대장 루카에게 즉시 보고하고, 담당 재배정(멀티 지원) 또는 일정 재조정을 승인받아라.")
    if ft["type"]:
        esc += (f" 복구 후에는 mission_gate.py의 {ft['type']} 유형 체크리스트로 재검수해 게이트를 다시 통과시켜라.")
    playbook.append({"strategy": "escalate", "title": "에스컬레이션·재검수", "detail": esc, "added_hours": None})

    return {
        "failed": failed_id,
        "failed_title": ft["title"],
        "on_critical_path": cpm["critical"][failed_id],
        "direct_impact": direct,
        "indirect_impact": indirect,
        "unaffected": unaffected,
        "blocked_count": len(blocked),
        "remaining_makespan": rem_makespan,
        "playbook": playbook,
    }


# ---------------------------------------------------------------- 결과 조립

def analyze(tasks, fanout_threshold=3):
    cpm = compute_cpm(tasks)
    bottlenecks = forecast_bottlenecks(cpm, fanout_threshold=fanout_threshold)
    rows = []
    for u in cpm["order"]:
        t = cpm["by_id"][u]
        rows.append({
            "id": u, "title": t["title"], "duration": t["duration"],
            "depends_on": cpm["preds"][u], "successors": cpm["succs"][u],
            "owner": t["owner"], "resource": t["resource"], "type": t["type"],
            "es": cpm["es"][u], "ef": cpm["ef"][u],
            "ls": cpm["ls"][u], "lf": cpm["lf"][u],
            "slack": cpm["slack"][u], "critical": cpm["critical"][u],
            "fan_out": len(cpm["succs"][u]),
            "descendant_count": len(cpm["descendants"][u]),
        })
    return cpm, {
        "makespan_hours": cpm["makespan"],
        "critical_path": cpm["critical_path"],
        "tasks": rows,
        "bottlenecks": bottlenecks,
    }


def print_analysis(mission_title, result):
    print(f"임무 그래프 예보 — {mission_title}")
    print(f"전체 예상 기간: {fmt_num(result['makespan_hours'])}h | 작업 {len(result['tasks'])}개")
    print(f"임계경로: {' → '.join(result['critical_path']) if result['critical_path'] else '(없음)'}")
    print()
    print(f"{'작업':<16}{'기간':>6}{'ES':>7}{'EF':>7}{'LS':>7}{'LF':>7}{'여유':>7}  임계  담당")
    for r in result["tasks"]:
        print(f"{r['id']:<16}{fmt_num(r['duration']):>6}{fmt_num(r['es']):>7}{fmt_num(r['ef']):>7}"
              f"{fmt_num(r['ls']):>7}{fmt_num(r['lf']):>7}{fmt_num(r['slack']):>7}  "
              f"{'*' if r['critical'] else ' '}     {r['owner'] or '-'}  {r['title']}")
    print()
    print("병목 예보:")
    if not result["bottlenecks"]:
        print("  - 특이 병목 없음")
    for b in result["bottlenecks"]:
        print(f"  - [{b['kind']}] {b['detail']}")


def print_forecast(fc, makespan):
    print(f"가상 실패 주입 — {fc['failed']} ({fc['failed_title']})"
          + (" [임계경로 작업]" if fc["on_critical_path"] else ""))
    print(f"직접 영향({len(fc['direct_impact'])}): {', '.join(fc['direct_impact']) or '없음'}")
    print(f"간접 영향({len(fc['indirect_impact'])}): {', '.join(fc['indirect_impact']) or '없음'}")
    print(f"무영향({len(fc['unaffected'])}): {', '.join(fc['unaffected']) or '없음'}")
    if fc["remaining_makespan"] is not None:
        print(f"실패 후 완주 가능한 부분의 기간: {fmt_num(fc['remaining_makespan'])}h (전체 계획 {fmt_num(makespan)}h)")
    print()
    print("복구 플레이북:")
    for p in fc["playbook"]:
        print(f"  - [{p['strategy']}] {p['title']}: {p['detail']}")


# ---------------------------------------------------------------- HTML 리포트

def build_html(mission_title, result, cpm, forecast=None):
    esc = html_mod.escape
    by_id = cpm["by_id"]
    # 레이아웃: x = 레이어, y = 레이어 내 순서(ES, id 순)
    layers = defaultdict(list)
    for u in cpm["order"]:
        layers[cpm["layer"][u]].append(u)
    for lv in layers:
        layers[lv].sort(key=lambda u: (cpm["es"][u], u))
    NW, NH, GX, GY, PAD = 168, 54, 64, 22, 24
    pos = {}
    max_layer = max(layers) if layers else 0
    max_rows = max((len(v) for v in layers.values()), default=1)
    for lv, us in layers.items():
        for i, u in enumerate(us):
            pos[u] = (PAD + lv * (NW + GX), PAD + i * (NH + GY))
    width = PAD * 2 + (max_layer + 1) * NW + max_layer * GX
    height = PAD * 2 + max_rows * NH + (max_rows - 1) * GY

    failed_id = forecast["failed"] if forecast else None
    direct_set = set(forecast["direct_impact"]) if forecast else set()
    indirect_set = set(forecast["indirect_impact"]) if forecast else set()

    def node_class(u):
        if u == failed_id:
            return "node failed"
        if u in direct_set:
            return "node direct"
        if u in indirect_set:
            return "node indirect"
        return "node critical" if cpm["critical"][u] else "node"

    svg = [f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'xmlns="http://www.w3.org/2000/svg" role="img">']
    svg.append('<defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
               '<path d="M0,0 L7,3 L0,6 Z" fill="#666"/></marker>'
               '<marker id="arrC" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">'
               '<path d="M0,0 L7,3 L0,6 Z" fill="#c0392b"/></marker></defs>')
    for u in cpm["order"]:
        for p in cpm["preds"][u]:
            x1, y1 = pos[p][0] + NW, pos[p][1] + NH // 2
            x2, y2 = pos[u][0], pos[u][1] + NH // 2
            crit_edge = cpm["critical"][p] and cpm["critical"][u] and abs(cpm["ef"][p] - cpm["es"][u]) <= EPS
            cls = "edge critical" if crit_edge else "edge"
            marker = "arrC" if crit_edge else "arr"
            mx = (x1 + x2) // 2
            svg.append(f'<path class="{cls}" d="M{x1},{y1} C{mx},{y1} {mx},{y2} {x2},{y2}" marker-end="url(#{marker})"/>')
    for u in cpm["order"]:
        x, y = pos[u]
        t = by_id[u]
        title = t["title"] if len(t["title"]) <= 16 else t["title"][:15] + "…"
        svg.append(f'<g class="{node_class(u)}" data-task="{esc(u)}">'
                   f'<rect x="{x}" y="{y}" width="{NW}" height="{NH}" rx="8"/>'
                   f'<text class="tid" x="{x + 8}" y="{y + 19}">{esc(u)}</text>'
                   f'<text class="ttitle" x="{x + 8}" y="{y + 35}">{esc(title)}</text>'
                   f'<text class="tmeta" x="{x + 8}" y="{y + 49}">{fmt_num(t["duration"])}h · 여유 {fmt_num(cpm["slack"][u])}h</text>'
                   f'</g>')
    svg.append("</svg>")

    rows_html = []
    for r in result["tasks"]:
        mark = '<span class="badge crit">임계</span>' if r["critical"] else ""
        rows_html.append(
            f"<tr><td><code>{esc(r['id'])}</code></td><td>{esc(r['title'])}</td>"
            f"<td>{fmt_num(r['duration'])}</td><td>{fmt_num(r['es'])}</td><td>{fmt_num(r['ef'])}</td>"
            f"<td>{fmt_num(r['ls'])}</td><td>{fmt_num(r['lf'])}</td><td>{fmt_num(r['slack'])}</td>"
            f"<td>{mark}</td><td>{esc(r['owner'] or '-')}</td></tr>")
    bn_html = "".join(
        f"<li><span class='badge'>{esc(b['kind'])}</span> {esc(b['detail'])}</li>"
        for b in result["bottlenecks"]) or "<li>특이 병목 없음</li>"

    fc_html = ""
    if forecast:
        pb = "".join(
            f"<li><span class='badge'>{esc(p['strategy'])}</span> <strong>{esc(p['title'])}</strong> — {esc(p['detail'])}</li>"
            for p in forecast["playbook"])
        fc_html = f"""
<h2>가상 실패 주입: <code>{esc(forecast['failed'])}</code> ({esc(forecast['failed_title'])})</h2>
<ul>
<li><strong>직접 영향</strong> ({len(forecast['direct_impact'])}): {esc(', '.join(forecast['direct_impact']) or '없음')}</li>
<li><strong>간접 영향</strong> ({len(forecast['indirect_impact'])}): {esc(', '.join(forecast['indirect_impact']) or '없음')}</li>
<li><strong>무영향</strong> ({len(forecast['unaffected'])}): {esc(', '.join(forecast['unaffected']) or '없음')}</li>
</ul>
<h3>복구 플레이북</h3>
<ul>{pb}</ul>"""

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<title>임무 그래프 예보 — {esc(mission_title)}</title>
<style>
body {{ font-family: sans-serif; margin: 24px; color: #222; background: #fafafa; }}
h1 {{ font-size: 20px; }} h2 {{ font-size: 16px; margin-top: 28px; }}
.meta {{ color: #555; font-size: 13px; }}
.graph {{ background: #fff; border: 1px solid #ddd; border-radius: 10px; padding: 8px; overflow-x: auto; }}
.node rect {{ fill: #eef3fb; stroke: #5b7fa6; stroke-width: 1.2; }}
.node.critical rect {{ fill: #fdecea; stroke: #c0392b; stroke-width: 2; }}
.node.failed rect {{ fill: #333; stroke: #000; stroke-width: 2; }}
.node.failed text {{ fill: #fff; }}
.node.direct rect {{ fill: #fff3cd; stroke: #d39e00; stroke-width: 2; }}
.node.indirect rect {{ fill: #f3e8fd; stroke: #7d3c98; stroke-width: 1.5; }}
.tid {{ font-size: 12px; font-weight: bold; }}
.ttitle {{ font-size: 11px; }} .tmeta {{ font-size: 10px; fill: #555; }}
.node.failed .tmeta {{ fill: #ddd; }}
.edge {{ fill: none; stroke: #999; stroke-width: 1.2; }}
.edge.critical {{ stroke: #c0392b; stroke-width: 2; }}
table {{ border-collapse: collapse; background: #fff; font-size: 13px; }}
th, td {{ border: 1px solid #ddd; padding: 5px 9px; text-align: left; }}
th {{ background: #eef3fb; }}
.badge {{ background: #5b7fa6; color: #fff; border-radius: 8px; padding: 1px 7px; font-size: 11px; }}
.badge.crit {{ background: #c0392b; }}
.legend {{ font-size: 12px; color: #444; }}
</style>
</head>
<body>
<h1>임무 그래프 예보 — {esc(mission_title)}</h1>
<p class="meta">생성: {esc(now_iso())} · 전체 예상 기간 <strong>{fmt_num(result['makespan_hours'])}h</strong> ·
임계경로: <strong>{esc(' → '.join(result['critical_path']) or '(없음)')}</strong></p>
<div class="graph">
{''.join(svg)}
</div>
<p class="legend">범례: <span class="badge crit">임계</span> 임계경로 작업 ·
검정 = 실패 주입 작업 · 노랑 = 직접 영향 · 보라 = 간접 영향 · 파랑 = 일반 작업</p>
<h2>작업별 CPM</h2>
<table>
<tr><th>작업</th><th>제목</th><th>기간(h)</th><th>ES</th><th>EF</th><th>LS</th><th>LF</th><th>여유</th><th>임계</th><th>담당</th></tr>
{''.join(rows_html)}
</table>
<h2>병목 예보</h2>
<ul>{bn_html}</ul>
{fc_html}
</body>
</html>
"""


# ---------------------------------------------------------------- 연동 변환

PRIORITY_DURATION = {"high": 4.0, "normal": 2.0, "low": 1.0}


def convert_agenda(data: dict) -> dict:
    """agenda_tracker.py의 agenda.json을 임무 정의로 변환한다 (의존성 없음, 우선순위로 기간 추정)."""
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise MissionError("agenda 형식이 아닙니다 (items 리스트 필요).")
    tasks = []
    for it in data["items"]:
        if it.get("status") == "done":
            continue
        tasks.append({
            "id": f"agenda-{it['id']}",
            "title": it.get("title", ""),
            "duration": PRIORITY_DURATION.get(it.get("priority", "normal"), 2.0),
            "depends_on": [],
            "owner": it.get("owner", ""),
            "type": "ops",
        })
    if not tasks:
        raise MissionError("변환할 미완료 안건이 없습니다.")
    return {"mission": {"title": "안건 기반 임무 그래프 (agenda_tracker 연동)"}, "tasks": tasks}


def convert_gate(data: dict, mission_id: int) -> dict:
    """mission_gate.py의 missions.json에서 임무 1건을 체크리스트 직렬 DAG로 변환한다."""
    if not isinstance(data, dict) or not isinstance(data.get("missions"), list):
        raise MissionError("mission_gate 형식이 아닙니다 (missions 리스트 필요).")
    m = next((x for x in data["missions"] if x.get("id") == mission_id), None)
    if m is None:
        raise MissionError(f"ID {mission_id}인 임무를 찾을 수 없습니다.")
    tasks = []
    prev = None
    for ci in m["checklist"]:
        tid = f"gate-{ci['item_id']}"
        tasks.append({
            "id": tid,
            "title": ci["name"],
            "duration": 0.5 if ci["passed"] else 1.0,
            "depends_on": [prev] if prev else [],
            "owner": ci.get("checked_by", "") or m.get("owner", ""),
            "type": m["type"],
            "retryable": True,
        })
        prev = tid
    return {"mission": {"title": f"게이트 체크리스트 그래프 — [{m['id']}] {m['title']}"}, "tasks": tasks}


# ---------------------------------------------------------------- CLI

def _load_or_die(path_str):
    try:
        return load_mission_file(Path(path_str))
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        raise SystemExit(1)


def cmd_analyze(args) -> int:
    mission = _load_or_die(args.file)
    try:
        cpm, result = analyze(mission["tasks"], fanout_threshold=args.fanout)
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    print_analysis(mission["mission"]["title"], result)
    if args.json:
        out = {"mission": mission["mission"], "generated_at": now_iso(), **result}
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nJSON 결과 저장: {args.json}")
    if args.html:
        Path(args.html).parent.mkdir(parents=True, exist_ok=True)
        Path(args.html).write_text(build_html(mission["mission"]["title"], result, cpm), encoding="utf-8")
        print(f"HTML 리포트 저장: {args.html}")
    return 0


def cmd_forecast(args) -> int:
    mission = _load_or_die(args.file)
    try:
        cpm, result = analyze(mission["tasks"], fanout_threshold=args.fanout)
        fc = inject_failure(mission["tasks"], cpm, args.fail)
    except MissionError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    print_analysis(mission["mission"]["title"], result)
    print()
    print_forecast(fc, result["makespan_hours"])
    if args.json:
        out = {"mission": mission["mission"], "generated_at": now_iso(), **result, "forecast": fc}
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nJSON 결과 저장: {args.json}")
    if args.html:
        Path(args.html).parent.mkdir(parents=True, exist_ok=True)
        Path(args.html).write_text(build_html(mission["mission"]["title"], result, cpm, fc), encoding="utf-8")
        print(f"HTML 리포트 저장: {args.html}")
    return 0


def _convert_and_write(converted, out_str):
    converted = normalize_mission(converted)
    out = Path(out_str)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(converted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"임무 정의 생성 완료: {out} (작업 {len(converted['tasks'])}개)")
    print(f"다음: python3 mission_graph.py analyze {out}")
    return 0


def cmd_from_agenda(args) -> int:
    p = Path(args.file)
    if not p.exists():
        print(f"오류: 파일을 찾을 수 없습니다: {p}", file=sys.stderr)
        return 1
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return _convert_and_write(convert_agenda(data), args.out)
    except (json.JSONDecodeError, MissionError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


def cmd_from_gate(args) -> int:
    p = Path(args.file)
    if not p.exists():
        print(f"오류: 파일을 찾을 수 없습니다: {p}", file=sys.stderr)
        return 1
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return _convert_and_write(convert_gate(data, args.mission_id), args.out)
    except (json.JSONDecodeError, MissionError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mission_graph.py", description="루루 크루 임무 그래프 예보관 (CPM·병목·실패 예보)")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("analyze", help="임계경로 계산 + 병목 예보")
    s.add_argument("file", help="임무 정의 파일 (JSON/YAML)")
    s.add_argument("--html", default=None, help="HTML 리포트 출력 경로")
    s.add_argument("--json", default=None, help="JSON 결과 출력 경로")
    s.add_argument("--fanout", type=int, default=3, help="fan-out 병목 임계값 (기본 3)")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("forecast", help="가상 실패 주입 + 복구 플레이북")
    s.add_argument("file", help="임무 정의 파일 (JSON/YAML)")
    s.add_argument("--fail", required=True, help="실패시킬 작업 id")
    s.add_argument("--html", default=None, help="HTML 리포트 출력 경로")
    s.add_argument("--json", default=None, help="JSON 결과 출력 경로")
    s.add_argument("--fanout", type=int, default=3, help="fan-out 병목 임계값 (기본 3)")
    s.set_defaults(func=cmd_forecast)

    s = sub.add_parser("from-agenda", help="agenda_tracker의 agenda.json을 임무 정의로 변환")
    s.add_argument("file", help="agenda.json 경로")
    s.add_argument("--out", required=True, help="출력 임무 정의 JSON 경로")
    s.set_defaults(func=cmd_from_agenda)

    s = sub.add_parser("from-gate", help="mission_gate의 missions.json 임무를 체크리스트 DAG로 변환")
    s.add_argument("file", help="missions.json 경로")
    s.add_argument("--mission-id", type=int, required=True, help="임무 ID")
    s.add_argument("--out", required=True, help="출력 임무 정의 JSON 경로")
    s.set_defaults(func=cmd_from_gate)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
