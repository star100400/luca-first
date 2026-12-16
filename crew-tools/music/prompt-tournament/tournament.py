#!/usr/bin/env python3
"""tournament.py — Suno 프롬프트 토너먼트: 변형 생성 → 블라인드 A/B 투표 → Elo → 진화 → 기여도 리포트.

기본 프롬프트(장르·무드·악기·보컬·템포·질감 요소)를 치환해 익명 변형을 만들고,
블라인드 청취 투표 페이지(HTML)로 대결 결과를 수집한 뒤 Elo 순위를 매기고,
상위 프롬프트를 교배·돌연변이시켜 다음 세대를 생성하며, 요소별 기여도를 분석한다.

Suno에는 공식 API가 없어 음원 생성·연결은 사용자가 수동으로 수행하는 전제다.
변형의 스타일 프롬프트를 Suno에 붙여넣어 곡을 만든 뒤, 투표 페이지에 음원 파일을
라벨별로 업로드해 연결하면 블라인드 대결을 진행할 수 있다.

사용 예:
  python3 tournament.py variants base.json -n 12 --seed 42 -o variants.json
  python3 tournament.py page variants.json -o vote.html
  python3 tournament.py elo results.json --variants variants.json
  python3 tournament.py evolve results.json variants.json -o gen2.json
  python3 tournament.py report results.json variants.json -o report.md

종료 코드: 0=정상, 2=입력 오류.
"""
import argparse
import html as html_mod
import json
import random
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- 요소 체계
# suno_checker.py의 스타일 태그 체계(장르/보컬/분위기/악기)와 충돌 규칙을 계승한다.
CATEGORY_ORDER = ["genre", "mood", "instrument", "vocal", "tempo", "texture"]
CATEGORY_KO = {
    "genre": "장르", "mood": "무드", "instrument": "악기",
    "vocal": "보컬", "tempo": "템포", "texture": "질감/프로덕션",
}
DEFAULT_POOLS = {
    "genre": ["k-pop", "j-pop", "rock", "ballad", "edm", "lofi", "jazz", "folk",
              "synthwave", "anime opening"],
    "mood": ["upbeat", "dreamy", "melancholic", "hopeful", "energetic", "calm",
             "romantic", "adventurous", "nostalgic", "dark"],
    "instrument": ["bright synth", "piano", "acoustic guitar", "electric guitar",
                   "strings", "orchestral", "chiptune", "lo-fi drums", "brass",
                   "bass guitar"],
    "vocal": ["female vocal", "male vocal", "duet vocal", "choir", "rap vocal",
              "instrumental"],
    "tempo": ["slow tempo", "mid tempo", "fast tempo"],
    "texture": ["polished production", "spacious reverb", "vintage tape",
                "punchy mix", "minimalist arrangement", "raw live feel"],
}
MIN_VARIANTS, MAX_VARIANTS = 8, 16
DEFAULT_INITIAL, DEFAULT_K = 1500.0, 32.0


class InputError(Exception):
    """사용자 입력 오류 — 종료 코드 2로 보고한다 (트레이스백 없음)."""


# ---------------------------------------------------------------- 공통 유틸
def load_json(path, what="JSON 파일"):
    p = Path(path)
    if not p.exists():
        raise InputError(f"{what}을(를) 찾을 수 없습니다: {p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise InputError(f"{what} JSON 파싱 실패: {p} ({e})")
    except OSError as e:
        raise InputError(f"{what}을(를) 읽을 수 없습니다: {p} ({e})")


def write_json(path, payload):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def labels_for(n):
    out = []
    for i in range(n):
        s, x = "", i
        while True:
            s = chr(ord("A") + x % 26) + s
            x = x // 26 - 1
            if x < 0:
                break
        out.append(s)
    return out


def style_prompt_of(elements, extra_tags=None):
    parts = [elements[c] for c in CATEGORY_ORDER if elements.get(c)]
    parts += [t for t in (extra_tags or []) if t]
    seen, out = set(), []
    for t in parts:
        k = t.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(t.strip())
    return ", ".join(out)


def signature(elements):
    return tuple(elements.get(c, "") for c in CATEGORY_ORDER)


def is_conflicting(elements):
    """suno_checker.py의 스타일 충돌 규칙 중 요소 조합으로 표현 가능한 것만 검사."""
    genre = (elements.get("genre") or "").lower()
    tempo = (elements.get("tempo") or "").lower()
    inst = (elements.get("instrument") or "").lower()
    mood = (elements.get("mood") or "").lower()
    if "ballad" in genre and "fast" in tempo:
        return "느린 발라드 장르와 빠른 템포가 충돌"
    if "acoustic" in inst and genre in ("edm", "synthwave"):
        return "어쿠스틱 악기와 강한 전자음악 장르가 충돌"
    if mood in ("calm",) and "fast" in tempo and genre == "ballad":
        return "차분한 발라드와 빠른 템포가 충돌"
    return None


def dedup_keep(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# ---------------------------------------------------------------- 기본 프롬프트
def parse_base(data):
    """base.json 파싱. {"elements": {...}} 또는 평면 {"genre": ...} 형식을 모두 허용."""
    if not isinstance(data, dict):
        raise InputError("기본 프롬프트 파일은 JSON 객체여야 합니다.")
    raw_elements = data.get("elements") if isinstance(data.get("elements"), dict) else data
    elements = {}
    for cat in CATEGORY_ORDER:
        v = raw_elements.get(cat)
        if v is not None:
            if not isinstance(v, str) or not v.strip():
                raise InputError(f"요소 '{cat}' 값이 비어 있거나 문자열이 아닙니다: {v!r}")
            elements[cat] = v.strip()
    unknown = [k for k in raw_elements if k not in CATEGORY_ORDER
               and k not in ("elements", "pools", "fixed", "extra_tags", "title",
                             "lyrics_theme", "seed")]
    if unknown:
        raise InputError(f"알 수 없는 요소 카테고리: {unknown} (허용: {CATEGORY_ORDER})")
    if len(elements) < 3:
        raise InputError(f"기본 프롬프트 요소가 너무 적습니다 ({len(elements)}개). "
                         f"{CATEGORY_ORDER} 중 최소 3개를 지정하세요.")
    pools_in = data.get("pools") or {}
    if not isinstance(pools_in, dict):
        raise InputError("'pools'는 카테고리별 후보 목록 객체여야 합니다.")
    pools = {}
    for cat, base_val in elements.items():
        custom = pools_in.get(cat)
        if custom is not None:
            if not isinstance(custom, list) or not all(isinstance(x, str) and x.strip() for x in custom):
                raise InputError(f"pools['{cat}']는 비어 있지 않은 문자열 목록이어야 합니다.")
            pools[cat] = dedup_keep([base_val] + [x.strip() for x in custom])
        else:
            pools[cat] = dedup_keep([base_val] + DEFAULT_POOLS.get(cat, []))
    fixed = data.get("fixed") or []
    if not isinstance(fixed, list) or any(f not in elements for f in fixed):
        raise InputError(f"'fixed'는 요소 카테고리 목록이어야 합니다: {fixed!r}")
    extra_tags = data.get("extra_tags") or []
    if not isinstance(extra_tags, list) or not all(isinstance(x, str) for x in extra_tags):
        raise InputError("'extra_tags'는 문자열 목록이어야 합니다.")
    return {
        "title": data.get("title") or "무제 토너먼트",
        "elements": elements,
        "pools": pools,
        "fixed": list(fixed),
        "extra_tags": extra_tags,
        "lyrics_theme": data.get("lyrics_theme") or "",
    }


def check_n(n, what="변형 수"):
    if not isinstance(n, int) or not (MIN_VARIANTS <= n <= MAX_VARIANTS):
        raise InputError(f"{what}는 {MIN_VARIANTS}~{MAX_VARIANTS} 범위여야 합니다: {n}")


# ---------------------------------------------------------------- 변형 생성
def generate_variants(base, n, seed, generation=1):
    check_n(n)
    elements = base["elements"]
    pools = base["pools"]
    variable = [c for c in CATEGORY_ORDER if c in elements and c not in base["fixed"]
                and len(pools.get(c, [])) >= 2]
    if not variable:
        raise InputError("치환 가능한 요소가 없습니다. pools 후보를 늘리거나 fixed를 해제하세요.")
    conflict = is_conflicting(elements)
    if conflict:
        print(f"경고: 기본 프롬프트에 스타일 충돌 가능성이 있습니다 ({conflict}). "
              f"suno_checker.py 검수를 권장합니다.", file=sys.stderr)

    rng = random.Random(seed)
    used = {signature(elements)}
    raw = [{"elements": dict(elements), "changed": {}, "origin": "base", "parents": []}]
    for i in range(n - 1):
        k = 2 if i % 3 == 2 else 1  # 단일 치환과 이중 치환을 섞어 다양성 확보
        k = min(k, len(variable))
        made = None
        for _attempt in range(300):
            cats = rng.sample(variable, k)
            cand = dict(elements)
            changed = {}
            for cat in cats:
                choices = [v for v in pools[cat] if v != elements[cat]]
                new_val = rng.choice(choices)
                cand[cat] = new_val
                changed[cat] = {"from": elements[cat], "to": new_val}
            if signature(cand) in used or is_conflicting(cand):
                continue
            made = {"elements": cand, "changed": changed, "origin": "substitution",
                    "parents": []}
            break
        if made is None:
            raise InputError(f"중복 없는 변형 {n}개를 만들 후보가 부족합니다 "
                             f"({len(raw)}개까지 생성). pools를 넓혀주세요.")
        used.add(signature(made["elements"]))
        raw.append(made)

    order = list(range(n))
    rng.shuffle(order)  # 익명 라벨 배정을 섞어 원본이 드러나지 않게 한다
    labels = labels_for(n)
    variants = []
    for creation_idx, item in enumerate(raw):
        label = labels[order.index(creation_idx)]
        variants.append({
            "id": f"g{generation}v{creation_idx + 1:02d}",
            "label": label,
            "elements": item["elements"],
            "style_prompt": style_prompt_of(item["elements"], base["extra_tags"]),
            "changed": item["changed"],
            "origin": item["origin"],
            "parents": item["parents"],
            "is_base": item["origin"] == "base",
        })
    variants.sort(key=lambda v: v["label"])
    return {
        "tournament_id": f"t-{generation}-{seed}",
        "title": base["title"],
        "generation": generation,
        "seed": seed,
        "lyrics_theme": base["lyrics_theme"],
        "extra_tags": base["extra_tags"],
        "fixed": base["fixed"],
        "base": {"elements": elements,
                 "style_prompt": style_prompt_of(elements, base["extra_tags"])},
        "pools": pools,
        "variants": variants,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


def load_variants(path):
    data = load_json(path, "변형 파일")
    if not isinstance(data, dict) or not isinstance(data.get("variants"), list) or not data["variants"]:
        raise InputError(f"변형 파일 형식이 올바르지 않습니다 (variants 목록 필요): {path}")
    seen_labels = set()
    for v in data["variants"]:
        if not isinstance(v, dict) or not v.get("label") or not isinstance(v.get("elements"), dict):
            raise InputError(f"변형 항목 형식이 올바르지 않습니다: {v!r}")
        if v["label"] in seen_labels:
            raise InputError(f"익명 라벨이 중복됩니다: {v['label']}")
        seen_labels.add(v["label"])
    return data


# ---------------------------------------------------------------- 대결 일정
def round_robin_rounds(labels):
    """서클 방식으로 라운드별 대진표를 만든다 (홀수면 한 명씩 쉼)."""
    players = list(labels)
    if len(players) % 2 == 1:
        players.append(None)
    m = len(players)
    rounds = []
    arr = players[:]
    for _ in range(m - 1):
        pairs = []
        for i in range(m // 2):
            a, b = arr[i], arr[m - 1 - i]
            if a is not None and b is not None:
                pairs.append([a, b])
        rounds.append(pairs)
        arr = [arr[0], arr[-1]] + arr[1:-1]
    return rounds


def build_schedule(labels, rounds, seed):
    all_rounds = round_robin_rounds(labels)
    if rounds < 1 or rounds > len(all_rounds):
        raise InputError(f"라운드 수는 1~{len(all_rounds)} 범위여야 합니다: {rounds}")
    matches = [pair for rnd in all_rounds[:rounds] for pair in rnd]
    random.Random(seed).shuffle(matches)
    return matches


# ---------------------------------------------------------------- 투표 페이지
def render_vote_page(variants_data, matches, min_listen):
    labels = [v["label"] for v in variants_data["variants"]]
    title = variants_data.get("title") or "Suno 프롬프트 토너먼트"
    gen = variants_data.get("generation", 1)
    tid = variants_data.get("tournament_id", "")
    label_rows = "\n".join(
        f'<div class="audio-row"><strong>후보 {html_mod.escape(l)}</strong>'
        f'<input type="file" accept="audio/*" data-label="{html_mod.escape(l)}" class="file-input">'
        f'<input type="url" placeholder="또는 음원 URL" data-label="{html_mod.escape(l)}" class="url-input">'
        f'</div>'
        for l in labels)
    matches_json = json.dumps(matches, ensure_ascii=False).replace("</", "<\\/")
    labels_json = json.dumps(labels, ensure_ascii=False).replace("</", "<\\/")
    page = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__ — 블라인드 투표 (세대 __GEN__)</title>
<style>
body{font-family:system-ui,sans-serif;margin:0;padding:20px;background:#10131a;color:#e8ecf4}
h1{font-size:20px} .note{background:#1b2030;border:1px solid #333c55;border-radius:10px;padding:12px;margin:12px 0;font-size:14px;line-height:1.6}
.audio-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}
.audio-row strong{min-width:70px}
input[type=url]{flex:1;min-width:180px;padding:6px;border-radius:6px;border:1px solid #444;background:#0c0f16;color:#e8ecf4}
.cards{display:flex;gap:16px;flex-wrap:wrap;margin:16px 0}
.card{flex:1;min-width:240px;background:#171c28;border:2px solid #2c3550;border-radius:14px;padding:20px;text-align:center}
.card .big{font-size:44px;font-weight:800;margin:8px 0}
.card audio{width:100%;margin:10px 0}
.timer{font-variant-numeric:tabular-nums;color:#9fb4dd}
.timer.done{color:#7ee2a0;font-weight:700}
.bar{height:10px;background:#232a3d;border-radius:5px;overflow:hidden;margin:8px 0}
.bar>i{display:block;height:100%;background:#5b8cff;width:0%}
.vote-btns{display:flex;gap:10px;flex-wrap:wrap;justify-content:center;margin:14px 0}
button{padding:12px 20px;border-radius:10px;border:1px solid #3a4670;background:#24304f;color:#fff;font-size:15px;cursor:pointer}
button:disabled{opacity:.35;cursor:not-allowed}
button.draw{background:#333a4d}
textarea{width:100%;min-height:120px;background:#0c0f16;color:#cfe3ff;border:1px solid #333c55;border-radius:8px;padding:10px}
</style>
</head>
<body>
<div id="vote-app">
<h1>__TITLE__ — 블라인드 A/B 투표 (세대 __GEN__)</h1>
<div class="note">
<strong>블라인드 규칙:</strong> 후보는 익명 라벨(A, B, C…)로만 표시됩니다. 어떤 프롬프트인지 보지 말고 소리만으로 판단하세요.<br>
<strong>음원 연결 (수동 업로드 전제):</strong> Suno에는 공식 API가 없어 음원을 자동 생성·연결할 수 없습니다.
각 변형의 스타일 프롬프트로 Suno에서 곡을 만든 뒤, 아래에서 라벨별 음원 파일(mp3/wav 등)을 직접 업로드하거나 URL을 붙여넣어 연결하세요.<br>
<strong>최소 청취 시간:</strong> 양쪽 모두 <strong>__MIN_LISTEN__초</strong> 이상 들어야 투표 버튼이 활성화됩니다. 타이머가 차오르는 것을 확인하세요.
</div>
<h2>1. 라벨별 음원 연결</h2>
<div id="audio-setup">__LABEL_ROWS__</div>
<h2>2. 대결 투표</h2>
<div id="progress-text"></div>
<div class="bar"><i id="progress-bar"></i></div>
<div class="cards">
  <div class="card"><div>왼쪽 후보</div><div class="big" id="left-label">-</div>
    <audio id="audio-left" controls preload="metadata"></audio>
    <div class="timer" id="timer-left">청취 0.0초 / __MIN_LISTEN__초</div></div>
  <div class="card"><div>오른쪽 후보</div><div class="big" id="right-label">-</div>
    <audio id="audio-right" controls preload="metadata"></audio>
    <div class="timer" id="timer-right">청취 0.0초 / __MIN_LISTEN__초</div></div>
</div>
<div class="vote-btns">
  <button id="btn-left" disabled>왼쪽 승리</button>
  <button id="btn-draw" class="draw" disabled>무승부</button>
  <button id="btn-right" disabled>오른쪽 승리</button>
  <button id="btn-undo">직전 투표 취소</button>
</div>
<h2>3. 결과 내보내기</h2>
<p>모든 대결이 끝나면 결과를 JSON으로 내보내 <code>tournament.py elo results.json</code>에 사용하세요.</p>
<div class="vote-btns">
  <button id="btn-download">results.json 다운로드</button>
  <button id="btn-copy">JSON 복사</button>
</div>
<textarea id="export-preview" readonly placeholder="투표 결과가 여기에 표시됩니다"></textarea>
</div>
<script>
const MIN_LISTEN = __MIN_LISTEN__;
const TOURNAMENT_ID = "__TID__";
const LABELS = __LABELS_JSON__;
const MATCHES = __MATCHES_JSON__;
const sources = {};
const results = [];
let idx = 0;
let listen = {left: 0, right: 0};

document.querySelectorAll(".file-input").forEach(inp => {
  inp.addEventListener("change", () => {
    const f = inp.files[0];
    if (f) { sources[inp.dataset.label] = URL.createObjectURL(f); renderMatch(); }
  });
});
document.querySelectorAll(".url-input").forEach(inp => {
  inp.addEventListener("change", () => {
    if (inp.value.trim()) { sources[inp.dataset.label] = inp.value.trim(); renderMatch(); }
  });
});

function trackListen(audioId, side) {
  const el = document.getElementById(audioId);
  setInterval(() => {
    if (!el.paused && !el.ended && el.currentTime > 0) {
      listen[side] += 0.1;
      updateTimers();
    }
  }, 100);
}
trackListen("audio-left", "left");
trackListen("audio-right", "right");

function updateTimers() {
  [["timer-left", listen.left], ["timer-right", listen.right]].forEach(([id, sec]) => {
    const el = document.getElementById(id);
    el.textContent = "청취 " + sec.toFixed(1) + "초 / " + MIN_LISTEN + "초";
    el.classList.toggle("done", sec >= MIN_LISTEN);
  });
  const ready = idx < MATCHES.length && listen.left >= MIN_LISTEN && listen.right >= MIN_LISTEN;
  ["btn-left", "btn-draw", "btn-right"].forEach(id => document.getElementById(id).disabled = !ready);
}

function renderMatch() {
  const done = idx >= MATCHES.length;
  document.getElementById("progress-text").textContent =
    done ? "모든 대결 완료 (" + MATCHES.length + "경기)" : "대결 " + (idx + 1) + " / " + MATCHES.length;
  document.getElementById("progress-bar").style.width =
    (MATCHES.length ? (idx / MATCHES.length * 100) : 0) + "%";
  listen = {left: 0, right: 0};
  if (!done) {
    const [a, b] = MATCHES[idx];
    document.getElementById("left-label").textContent = a;
    document.getElementById("right-label").textContent = b;
    const al = document.getElementById("audio-left"), ar = document.getElementById("audio-right");
    al.src = sources[a] || ""; ar.src = sources[b] || "";
    al.load(); ar.load();
  }
  updateTimers();
  refreshPreview();
}

function vote(winner) {
  if (idx >= MATCHES.length) return;
  const [a, b] = MATCHES[idx];
  results.push({a: a, b: b, winner: winner,
    listen_a_sec: Math.round(listen.left * 10) / 10,
    listen_b_sec: Math.round(listen.right * 10) / 10});
  idx += 1;
  renderMatch();
}
document.getElementById("btn-left").addEventListener("click", () => vote(MATCHES[idx][0]));
document.getElementById("btn-right").addEventListener("click", () => vote(MATCHES[idx][1]));
document.getElementById("btn-draw").addEventListener("click", () => vote("draw"));
document.getElementById("btn-undo").addEventListener("click", () => {
  if (results.length) { results.pop(); idx = Math.max(0, idx - 1); renderMatch(); }
});

function exportPayload() {
  return {tournament_id: TOURNAMENT_ID, exported_at: new Date().toISOString(), matches: results};
}
function refreshPreview() {
  document.getElementById("export-preview").value = JSON.stringify(exportPayload(), null, 2);
}
document.getElementById("btn-download").addEventListener("click", () => {
  const blob = new Blob([JSON.stringify(exportPayload(), null, 2)], {type: "application/json"});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "results.json"; a.click();
  URL.revokeObjectURL(a.href);
});
document.getElementById("btn-copy").addEventListener("click", async () => {
  const text = JSON.stringify(exportPayload(), null, 2);
  try { await navigator.clipboard.writeText(text); alert("JSON이 복사되었습니다."); }
  catch (e) { document.getElementById("export-preview").select(); document.execCommand("copy"); }
});
renderMatch();
</script>
</body>
</html>
"""
    return (page.replace("__TITLE__", html_mod.escape(str(title)))
                .replace("__GEN__", str(gen))
                .replace("__TID__", html_mod.escape(str(tid), quote=True))
                .replace("__MIN_LISTEN__", str(min_listen))
                .replace("__LABEL_ROWS__", label_rows)
                .replace("__LABELS_JSON__", labels_json)
                .replace("__MATCHES_JSON__", matches_json))


# ---------------------------------------------------------------- Elo
def normalize_matches(data, known_labels=None):
    if isinstance(data, dict):
        raw = data.get("matches")
        if raw is None:
            raise InputError("결과 파일에 'matches' 목록이 없습니다.")
    elif isinstance(data, list):
        raw = data
    else:
        raise InputError("결과 파일은 {'matches': [...]} 객체 또는 목록이어야 합니다.")
    if not isinstance(raw, list):
        raise InputError("'matches'는 목록이어야 합니다.")
    matches = []
    for i, m in enumerate(raw, 1):
        if not isinstance(m, dict):
            raise InputError(f"{i}번째 대결 항목이 객체가 아닙니다: {m!r}")
        a = m.get("a") or m.get("left")
        b = m.get("b") or m.get("right")
        if not a or not b or not isinstance(a, str) or not isinstance(b, str):
            raise InputError(f"{i}번째 대결에 양쪽 라벨(a/b)이 없습니다: {m!r}")
        if a == b:
            raise InputError(f"{i}번째 대결이 자기 자신과의 대결입니다: {a}")
        if known_labels is not None:
            for lab in (a, b):
                if lab not in known_labels:
                    raise InputError(f"{i}번째 대결의 라벨 '{lab}'이(가) 변형 목록에 없습니다.")
        w = m.get("winner", m.get("winner_label"))
        if w in ("draw", "tie", "무승부"):
            winner = None
        elif w == a or w in ("a", "left"):
            winner = a
        elif w == b or w in ("b", "right"):
            winner = b
        else:
            raise InputError(f"{i}번째 대결의 winner 값이 올바르지 않습니다: {w!r} "
                             f"(허용: '{a}', '{b}', 'draw')")
        matches.append({"a": a, "b": b, "winner": winner})
    return matches


def load_results(path, known_labels=None):
    data = load_json(path, "대결 결과 파일")
    matches = normalize_matches(data, known_labels)
    if not matches:
        raise InputError("대결 결과가 비어 있습니다. 투표를 먼저 진행하세요.")
    return matches


def expected_score(ra, rb):
    return 1.0 / (1.0 + 10 ** (-(ra - rb) / 400.0))


def compute_elo(matches, labels, initial=DEFAULT_INITIAL, k=DEFAULT_K):
    stats = {lab: {"label": lab, "rating": float(initial), "wins": 0, "losses": 0,
                   "draws": 0, "matches": 0} for lab in labels}
    for m in matches:
        a, b, w = m["a"], m["b"], m["winner"]
        sa, sb = stats[a], stats[b]
        ea = expected_score(sa["rating"], sb["rating"])
        if w is None:
            score_a = 0.5
            sa["draws"] += 1
            sb["draws"] += 1
        elif w == a:
            score_a = 1.0
            sa["wins"] += 1
            sb["losses"] += 1
        else:
            score_a = 0.0
            sb["wins"] += 1
            sa["losses"] += 1
        delta = k * (score_a - ea)
        sa["rating"] += delta
        sb["rating"] -= delta
        sa["matches"] += 1
        sb["matches"] += 1
    for s in stats.values():
        s["win_rate"] = ((s["wins"] + 0.5 * s["draws"]) / s["matches"]) if s["matches"] else 0.0
    ranking = sorted(stats.values(),
                     key=lambda s: (-s["rating"], -s["wins"], s["label"]))
    for i, s in enumerate(ranking, 1):
        s["rank"] = i
    return ranking


def elo_table_md(ranking, variants_by_label=None):
    lines = ["| 순위 | 라벨 | Elo | 승 | 패 | 무 | 경기 | 승률 |"
             + (" 스타일 프롬프트 |" if variants_by_label else ""),
             "|---:|:---:|---:|---:|---:|---:|---:|---:|"
             + ("---|" if variants_by_label else "")]
    for s in ranking:
        row = (f"| {s['rank']} | {s['label']} | {s['rating']:.1f} | {s['wins']} | "
               f"{s['losses']} | {s['draws']} | {s['matches']} | {s['win_rate'] * 100:.1f}% |")
        if variants_by_label:
            row += f" {variants_by_label[s['label']]['style_prompt']} |"
        lines.append(row)
    return "\n".join(lines)


# ---------------------------------------------------------------- 진화
def evolve_variants(variants_data, matches, n, n_elites, seed, initial=DEFAULT_INITIAL, k=DEFAULT_K):
    check_n(n, "다음 세대 변형 수")
    if n_elites < 2 or n_elites > n:
        raise InputError(f"엘리트 수는 2~{n} 범위여야 합니다: {n_elites}")
    variants = variants_data["variants"]
    by_label = {v["label"]: v for v in variants}
    ranking = compute_elo(matches, list(by_label), initial, k)
    elite_labels = [s["label"] for s in ranking[:n_elites]]
    elites = [by_label[lab] for lab in elite_labels]
    pools = variants_data.get("pools") or {}
    elements_cats = [c for c in CATEGORY_ORDER if c in elites[0]["elements"]]
    fixed = set(variants_data.get("fixed") or [])
    variable = [c for c in elements_cats if c not in fixed]
    extra_tags = variants_data.get("extra_tags") or []
    gen = int(variants_data.get("generation", 1)) + 1
    rng = random.Random(seed)

    children = []
    used = set()
    # 1) 엘리트 보존
    for v in elites:
        children.append({"elements": dict(v["elements"]), "changed": {}, "origin": "elite",
                         "parents": [v["id"]]})
        used.add(signature(v["elements"]))

    remaining = n - len(children)
    if remaining < 0:
        raise InputError("엘리트 수가 다음 세대 변형 수보다 많습니다.")
    n_cross = max(1, round(remaining * 0.6)) if remaining >= 2 else remaining
    n_mut = remaining - n_cross
    if remaining >= 2 and n_mut == 0:
        n_cross -= 1
        n_mut = 1

    def diff_cats(p1, p2):
        return [c for c in variable if p1["elements"].get(c) != p2["elements"].get(c)]

    # 2) 교배: 서로 2개 이상 요소가 다른 엘리트 쌍을 우선 사용해 양쪽 요소를 모두 물려받게 한다
    cross_pairs = [(elites[i], elites[j]) for i in range(len(elites))
                   for j in range(i + 1, len(elites)) if len(diff_cats(elites[i], elites[j])) >= 2]
    for _ in range(n_cross):
        made = None
        for _attempt in range(300):
            if cross_pairs:
                p1, p2 = rng.choice(cross_pairs)
            else:
                p1, p2 = rng.sample(elites, 2)
            diffs = diff_cats(p1, p2)
            if not diffs:
                continue
            child = {}
            from_p1 = from_p2 = False
            for cat in elements_cats:
                src = p1 if rng.random() < 0.5 else p2
                child[cat] = src["elements"][cat]
                if cat in diffs:
                    if src is p1:
                        from_p1 = True
                    else:
                        from_p2 = True
            if not (from_p1 and from_p2):
                continue
            if signature(child) in used or is_conflicting(child):
                continue
            if signature(child) in (signature(p1["elements"]), signature(p2["elements"])):
                continue
            changed = {c: {"from": p1["elements"][c], "to": child[c]}
                       for c in elements_cats if child[c] != p1["elements"][c]}
            made = {"elements": child, "changed": changed, "origin": "crossover",
                    "parents": [p1["id"], p2["id"]]}
            break
        if made is None:
            raise InputError("교배 자손을 만들 수 없습니다. 엘리트 간 요소 차이가 부족합니다.")
        used.add(signature(made["elements"]))
        children.append(made)

    # 3) 돌연변이: 엘리트 하나를 골라 요소 1개를 풀의 다른 값으로 치환
    for _ in range(n_mut):
        made = None
        for _attempt in range(300):
            parent = rng.choice(elites)
            cats = [c for c in variable if len(pools.get(c, [])) >= 2]
            if not cats:
                raise InputError("돌연변이에 쓸 요소 풀이 없습니다.")
            cat = rng.choice(cats)
            choices = [v for v in pools[cat] if v != parent["elements"][cat]]
            child = dict(parent["elements"])
            child[cat] = rng.choice(choices)
            if signature(child) in used or is_conflicting(child):
                continue
            made = {"elements": child,
                    "changed": {cat: {"from": parent["elements"][cat], "to": child[cat]}},
                    "origin": "mutation", "parents": [parent["id"]]}
            break
        if made is None:
            raise InputError("돌연변이 자손을 만들 수 없습니다. pools를 넓혀주세요.")
        used.add(signature(made["elements"]))
        children.append(made)

    order = list(range(len(children)))
    rng.shuffle(order)
    labels = labels_for(len(children))
    out_variants = []
    for creation_idx, item in enumerate(children):
        out_variants.append({
            "id": f"g{gen}v{creation_idx + 1:02d}",
            "label": labels[order.index(creation_idx)],
            "elements": item["elements"],
            "style_prompt": style_prompt_of(item["elements"], extra_tags),
            "changed": item["changed"],
            "origin": item["origin"],
            "parents": item["parents"],
            "is_base": False,
        })
    out_variants.sort(key=lambda v: v["label"])
    return {
        "tournament_id": f"t-{gen}-{seed}",
        "title": variants_data.get("title") or "무제 토너먼트",
        "generation": gen,
        "seed": seed,
        "lyrics_theme": variants_data.get("lyrics_theme", ""),
        "extra_tags": extra_tags,
        "fixed": list(fixed),
        "base": variants_data.get("base"),
        "pools": pools,
        "elites": elite_labels,
        "variants": out_variants,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }


# ---------------------------------------------------------------- 기여도 리포트
def element_contribution(matches, variants_by_label, ranking):
    rating_by_label = {s["label"]: s["rating"] for s in ranking}
    cats = [c for c in CATEGORY_ORDER
            if any(c in v["elements"] for v in variants_by_label.values())]
    stats = {c: defaultdict(lambda: {"matches": 0, "wins": 0, "losses": 0, "draws": 0})
             for c in cats}
    for m in matches:
        va, vb = variants_by_label[m["a"]], variants_by_label[m["b"]]
        for cat in cats:
            for var, is_winner_side in ((va, m["winner"] == m["a"]), (vb, m["winner"] == m["b"])):
                st = stats[cat][var["elements"][cat]]
                st["matches"] += 1
                if m["winner"] is None:
                    st["draws"] += 1
                elif is_winner_side:
                    st["wins"] += 1
                else:
                    st["losses"] += 1
    result = {}
    for cat in cats:
        rows = []
        for value, st in stats[cat].items():
            carriers = [lab for lab, v in variants_by_label.items() if v["elements"].get(cat) == value]
            avg_elo = sum(rating_by_label[l] for l in carriers) / len(carriers)
            win_rate = (st["wins"] + 0.5 * st["draws"]) / st["matches"] if st["matches"] else 0.0
            rows.append({"value": value, "variants": carriers, "avg_elo": avg_elo,
                         "win_rate": win_rate, "lift": win_rate - 0.5, **st})
        rows.sort(key=lambda r: (-r["win_rate"], -r["matches"], r["value"]))
        result[cat] = rows
    return result


def render_report(variants_data, matches, initial=DEFAULT_INITIAL, k=DEFAULT_K):
    variants_by_label = {v["label"]: v for v in variants_data["variants"]}
    ranking = compute_elo(matches, list(variants_by_label), initial, k)
    contrib = element_contribution(matches, variants_by_label, ranking)
    champ = ranking[0]
    champ_v = variants_by_label[champ["label"]]
    draws = sum(1 for m in matches if m["winner"] is None)
    lines = []
    lines.append(f"# Suno 프롬프트 토너먼트 기여도 리포트 — {variants_data.get('title', '무제')}")
    lines.append("")
    lines.append(f"- 세대: {variants_data.get('generation', 1)} / 변형 {len(variants_by_label)}개 / "
                 f"대결 {len(matches)}경기 (무승부 {draws}경기)")
    lines.append(f"- Elo 설정: 초기 {initial:.0f}, K={k:.0f}, 무승부 0.5점")
    lines.append(f"- 우승 후보: **{champ['label']}** (Elo {champ['rating']:.1f}, "
                 f"{champ['wins']}승 {champ['losses']}패 {champ['draws']}무)")
    lines.append(f"- 우승 스타일 프롬프트: `{champ_v['style_prompt']}`")
    lines.append("")
    lines.append("## Elo 순위표")
    lines.append("")
    lines.append(elo_table_md(ranking, variants_by_label))
    lines.append("")
    lines.append("## 요소별 기여도")
    lines.append("")
    lines.append("승률은 해당 요소값을 가진 변형이 참여한 대결에서 (승 + 0.5×무) / 경기로 계산한다. "
                 "리프트는 승률에서 무작위 기준선 50%를 뺀 값이다.")
    insights = []
    for cat in CATEGORY_ORDER:
        if cat not in contrib:
            continue
        rows = contrib[cat]
        lines.append("")
        lines.append(f"### {CATEGORY_KO[cat]} ({cat})")
        lines.append("")
        if len(rows) == 1:
            lines.append(f"- 모든 변형이 `{rows[0]['value']}` 하나로 동일해 기여도 판정 불가 (변형 없음).")
            continue
        lines.append("| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
        for r in rows:
            lines.append(f"| {r['value']} | {r['win_rate'] * 100:.1f}% | {r['lift'] * 100:+.1f}%p | "
                         f"{r['wins']} | {r['losses']} | {r['draws']} | {r['matches']} | "
                         f"{r['avg_elo']:.1f} | {', '.join(r['variants'])} |")
        best = rows[0]
        worst = rows[-1]
        if abs(best["win_rate"] - worst["win_rate"]) < 1e-9:
            insights.append(f"{CATEGORY_KO[cat]}에서는 요소값 간 승률 차이가 없어 "
                            f"({best['win_rate'] * 100:.1f}%) 이번 세대에서는 승패를 가른 요소로 보기 어렵다.")
        elif best["matches"] >= 3:
            insights.append(f"{CATEGORY_KO[cat]}에서는 `{best['value']}`가 승률 "
                            f"{best['win_rate'] * 100:.1f}%({best['matches']}경기)로 가장 강했고, "
                            f"`{worst['value']}`는 {worst['win_rate'] * 100:.1f}%로 가장 약했다.")
        else:
            insights.append(f"{CATEGORY_KO[cat]}의 1위 `{best['value']}`는 표본이 "
                            f"{best['matches']}경기뿐이라 표본 부족 — 다음 세대 대결을 더 돌려 확인이 필요하다.")
    lines.append("")
    lines.append("## 인사이트")
    lines.append("")
    for ins in insights:
        lines.append(f"- {ins}")
    lines.append(f"- 다음 세대 추천: 우승 프롬프트 `{champ_v['style_prompt']}`를 축으로, "
                 f"각 요소 1위 값을 조합한 교배 자손을 우선 시험하세요 (`evolve` 명령이 자동 생성).")
    lines.append("")
    lines.append("## 방법론 메모")
    lines.append("")
    lines.append("- 블라인드 투표: 투표 페이지는 익명 라벨만 표시하므로 프롬프트 선입견이 개입하지 않는다.")
    lines.append("- Elo는 대결 순서대로 순차 갱신되며, 동점(무승부)은 양쪽 0.5점으로 처리된다.")
    lines.append("- 요소 기여도는 상관 지표다. 요소가 함께 바뀌는 변형이 많으면 개별 효과와 교호작용이 섞이므로, "
                 "표본이 적은 요소값은 다음 세대에서 단독 치환으로 재검증하는 것이 좋다.")
    lines.append("")
    lines.append(f"생성: tournament.py report ({datetime.now().isoformat(timespec='seconds')})")
    return "\n".join(lines) + "\n", ranking, contrib


# ---------------------------------------------------------------- CLI
def cmd_variants(args):
    base = parse_base(load_json(args.base, "기본 프롬프트 파일"))
    data = generate_variants(base, args.n, args.seed)
    if args.out:
        write_json(args.out, data)
        print(f"변형 {len(data['variants'])}개 생성 → {args.out} (세대 {data['generation']}, seed {args.seed})")
        for v in data["variants"]:
            mark = " (원본)" if v["is_base"] else ""
            changed = ", ".join(f"{CATEGORY_KO[c]} {d['from']}→{d['to']}"
                                for c, d in v["changed"].items()) or "변경 없음"
            print(f"  {v['label']} [{v['id']}]{mark} {v['style_prompt']}  | {changed}")
        print("다음 단계: 각 스타일 프롬프트로 Suno에서 곡을 만들고 "
              f"`tournament.py page {args.out} -o vote.html`로 투표 페이지를 여세요.")
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_page(args):
    data = load_variants(args.variants)
    labels = [v["label"] for v in data["variants"]]
    if args.min_listen < 0:
        raise InputError(f"최소 청취 시간은 0 이상이어야 합니다: {args.min_listen}")
    seed = args.seed if args.seed is not None else data.get("seed", 42)
    matches = build_schedule(labels, args.rounds, seed)
    page = render_vote_page(data, matches, args.min_listen)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    counts = Counter(lab for pair in matches for lab in pair)
    print(f"투표 페이지 생성 → {out} (대결 {len(matches)}경기, 라벨당 {min(counts.values())}~"
          f"{max(counts.values())}경기, 최소 청취 {args.min_listen}초)")
    print("브라우저로 열어 라벨별 음원 파일을 업로드한 뒤 투표하고, results.json을 내려받으세요.")
    return 0


def cmd_elo(args):
    variants_by_label = None
    known = None
    if args.variants:
        vdata = load_variants(args.variants)
        variants_by_label = {v["label"]: v for v in vdata["variants"]}
        known = set(variants_by_label)
    matches = load_results(args.results, known)
    labels = sorted(known) if known else sorted({m["a"] for m in matches} | {m["b"] for m in matches})
    ranking = compute_elo(matches, labels, args.initial, args.k)
    if args.json or args.out:
        payload = {"initial": args.initial, "k": args.k, "matches": len(matches),
                   "ranking": [{kk: (round(vv, 2) if kk in ("rating", "win_rate") else vv)
                                for kk, vv in s.items()} for s in ranking]}
        if args.out:
            write_json(args.out, payload)
            print(f"Elo 결과 저장 → {args.out}")
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
    if not args.json:
        print(f"Elo 순위표 (초기 {args.initial:.0f}, K={args.k:.0f}, {len(matches)}경기)")
        print(elo_table_md(ranking, variants_by_label))
    return 0


def cmd_evolve(args):
    vdata = load_variants(args.variants)
    known = {v["label"] for v in vdata["variants"]}
    matches = load_results(args.results, known)
    n = args.n if args.n is not None else len(vdata["variants"])
    seed = args.seed if args.seed is not None else int(vdata.get("seed", 42)) + 1
    data = evolve_variants(vdata, matches, n, args.elites, seed, args.initial, args.k)
    if args.out:
        write_json(args.out, data)
        origins = Counter(v["origin"] for v in data["variants"])
        print(f"세대 {data['generation']} 변형 {len(data['variants'])}개 생성 → {args.out} "
              f"(엘리트 {', '.join(data['elites'])} 보존, 구성: {dict(origins)})")
        for v in data["variants"]:
            print(f"  {v['label']} [{v['id']}] {v['origin']} 부모={','.join(v['parents']) or '-'} "
                  f"{v['style_prompt']}")
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def cmd_report(args):
    vdata = load_variants(args.variants)
    known = {v["label"] for v in vdata["variants"]}
    matches = load_results(args.results, known)
    md, ranking, contrib = render_report(vdata, matches, args.initial, args.k)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"기여도 리포트 저장 → {out} (우승 {ranking[0]['label']}, Elo {ranking[0]['rating']:.1f})")
    if args.json:
        payload = {"ranking": ranking, "contribution": contrib}
        print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))
    elif not args.out:
        print(md)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Suno 프롬프트 토너먼트 (변형→블라인드 투표→Elo→진화→기여도 리포트)")
    sub = p.add_subparsers(dest="cmd", required=True)

    pv = sub.add_parser("variants", help="기본 프롬프트에서 익명 변형 생성")
    pv.add_argument("base", help="기본 프롬프트 JSON (elements/pools/fixed)")
    pv.add_argument("-n", type=int, default=12, help=f"변형 수 {MIN_VARIANTS}~{MAX_VARIANTS} (기본 12)")
    pv.add_argument("--seed", type=int, default=42, help="난수 시드 (기본 42, 재현 가능)")
    pv.add_argument("-o", "--out", default=None, help="변형 JSON 저장 경로 (미지정 시 화면 JSON 출력)")

    pp = sub.add_parser("page", help="블라인드 A/B 투표 HTML 페이지 생성")
    pp.add_argument("variants", help="variants 명령이 만든 변형 JSON")
    pp.add_argument("-o", "--out", default="vote.html", help="HTML 저장 경로 (기본 vote.html)")
    pp.add_argument("--rounds", type=int, default=3, help="라운드 로빈 라운드 수 (기본 3)")
    pp.add_argument("--min-listen", type=int, default=4, help="최소 청취 시간 초 (기본 4)")
    pp.add_argument("--seed", type=int, default=None, help="대진 순서 시드 (기본: 변형 파일의 seed)")

    pe = sub.add_parser("elo", help="대결 결과로 Elo 순위표 계산")
    pe.add_argument("results", help="투표 페이지가 내보낸 results.json")
    pe.add_argument("--variants", default=None, help="변형 JSON (라벨 검증·프롬프트 표시용)")
    pe.add_argument("--initial", type=float, default=DEFAULT_INITIAL, help="초기 레이팅 (기본 1500)")
    pe.add_argument("--k", type=float, default=DEFAULT_K, help="K 팩터 (기본 32)")
    pe.add_argument("--json", action="store_true", help="JSON 출력")
    pe.add_argument("-o", "--out", default=None, help="Elo JSON 저장 경로")

    pv2 = sub.add_parser("evolve", help="상위 프롬프트 교배·돌연변이로 다음 세대 생성")
    pv2.add_argument("results", help="대결 결과 JSON")
    pv2.add_argument("variants", help="현재 세대 변형 JSON")
    pv2.add_argument("-n", type=int, default=None, help="다음 세대 변형 수 (기본: 현재 세대와 동일)")
    pv2.add_argument("--elites", type=int, default=4, help="보존할 엘리트 수 (기본 4)")
    pv2.add_argument("--seed", type=int, default=None, help="난수 시드 (기본: 현재 seed+1)")
    pv2.add_argument("--initial", type=float, default=DEFAULT_INITIAL)
    pv2.add_argument("--k", type=float, default=DEFAULT_K)
    pv2.add_argument("-o", "--out", default=None, help="다음 세대 JSON 저장 경로")

    pr = sub.add_parser("report", help="요소별 기여도 분석 리포트 (마크다운)")
    pr.add_argument("results", help="대결 결과 JSON")
    pr.add_argument("variants", help="변형 JSON")
    pr.add_argument("--initial", type=float, default=DEFAULT_INITIAL)
    pr.add_argument("--k", type=float, default=DEFAULT_K)
    pr.add_argument("--json", action="store_true", help="JSON 출력")
    pr.add_argument("-o", "--out", default=None, help="리포트 저장 경로 (미지정 시 화면 출력)")

    args = p.parse_args(argv)
    dispatch = {"variants": cmd_variants, "page": cmd_page, "elo": cmd_elo,
                "evolve": cmd_evolve, "report": cmd_report}
    try:
        return dispatch[args.cmd](args)
    except InputError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    sys.exit(main())
