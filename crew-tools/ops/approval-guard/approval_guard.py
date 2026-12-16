#!/usr/bin/env python3
"""
approval_guard.py — 승인 피로 가드 (Approval Fatigue Guard)

중요 — 전처리 계층 선언:
  이 도구는 Muse 자체 승인 시스템을 우회하지 않는 전처리 계층이다.
  실제 승인을 대신하지 않으며, 승인 권한을 부여하지도 않는다.
  역할은 승인 요청을 정리·분류해 판단 품질을 높이는 것이다:
  위험점수를 계산해 3버킷으로 라우팅하고, 승인 지문으로 승인 후 내용 이탈을
  감지하며, 승인 이력에서 고무도장화(피로) 신호를 리포트한다.
  최종 승인/거부는 언제나 Muse의 실제 승인 카드와 사용자 본인이 한다.
  "자동 통과 후보" 버킷도 실제 자동 승인이 아니라, 낮은 위험이라
  가벼운 확인으로 충분하다는 분류 표시일 뿐이다.

기능:
  1. 위험점수 엔진 — 작업 유형·되돌리기 가능 여부·비용 규모·외부 전송 여부·
     데이터 민감도·범위(scope)·대상 신뢰도를 합산해 0~100 점수와 항목별 근거를 낸다.
  2. 3버킷 라우팅 — 자동 통과 후보(auto_candidate) / 검토 필요(review) /
     차단 권고(block_recommended). 임계값은 설정 파일/CLI로 변경 가능하다.
  3. 승인 지문 — 요청 내용을 정규화한 뒤 SHA-256 해시로 기록한다.
     승인 시점 지문과 실제 실행 요청 지문이 다르면 이탈(drift)로 감지하고,
     승인 유효기간(ttl)이 지나면 만료(expired)로 처리한다.
  4. 피로 지표 리포트 — 승인 이력에서 승인율, 심야(기본 23시~6시 KST) 승인 비율,
     연속 승인 패턴, 빠른 결정(고무도장 의심), 고위험 승인 비율을 계산한다.

기존 도구 연동 (읽기 전용, 기존 파일은 수정하지 않음):
  --mission-id 지정 시 ../data/missions.json (mission_gate.py 데이터)에서
  임무 존재를 확인하고, --agenda-id 지정 시 ../data/agenda.json
  (agenda_tracker.py 데이터)에서 안건 존재를 확인한다. 참조만 저장한다.

사용 예:
  python3 approval_guard.py assess --title "브리핑 파일 저장" --action write \\
      --target workspace/briefing.md --reversible --cost-level none --sensitivity internal
  python3 approval_guard.py assess --title "결제 실행" --action payment \\
      --target "Shop Pay" --irreversible --cost-krw 50000 --external --sensitivity personal
  python3 approval_guard.py list
  python3 approval_guard.py show 1
  python3 approval_guard.py decide 1 --decision approve --by 루안 --ttl-minutes 60
  python3 approval_guard.py verify 1 --exec-json samples/exec-1.json
  python3 approval_guard.py fatigue
  python3 approval_guard.py fatigue --out reports/fatigue.md
  python3 approval_guard.py config show
  python3 approval_guard.py config set --auto-threshold 25 --block-threshold 65

종료 코드:
  assess : 0=자동 통과 후보, 3=검토 필요, 4=차단 권고, 1=오류
  verify : 0=지문 일치·유효, 5=지문 이탈(drift), 6=만료(expired),
           1=오류(미승인/거부/없는 요청 등)
  그 외  : 0=성공, 1=실패, 2=사용법 오류(argparse)
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

KST = timezone(timedelta(hours=9))
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB = BASE_DIR / "data" / "approvals.json"
DEFAULT_CONFIG = BASE_DIR / "data" / "config.json"
DEFAULT_REPORT_DIR = BASE_DIR / "reports"
OPS_DATA_DIR = BASE_DIR.parent / "data"  # mission_gate/agenda_tracker 데이터 (읽기 전용 참조)

# ---------------------------------------------------------------------------
# 위험점수 가중치 (설정으로 덮어쓸 수 있는 기본값)
# ---------------------------------------------------------------------------
DEFAULT_WEIGHTS = {
    "action": {
        "read": 0, "write": 12, "schedule": 8, "send": 25, "exec": 30,
        "delete": 35, "payment": 38, "credential": 42, "share": 28,
    },
    "irreversible": 22,          # 되돌릴 수 없음
    "reversible_partial": 8,     # 부분적으로만 되돌릴 수 있음
    "cost_level": {"none": 0, "low": 4, "medium": 12, "high": 24},
    "external": 18,              # 외부 전송/외부 시스템 영향
    "sensitivity": {"public": 0, "internal": 5, "personal": 18, "secret": 32},
    "scope": {"single": 0, "bulk": 12, "all": 22},
    "unknown_target": 8,         # 대상이 비어 있거나 미상
}

VALID_ACTIONS = sorted(DEFAULT_WEIGHTS["action"].keys())
VALID_COST_LEVELS = ["none", "low", "medium", "high"]
VALID_SENSITIVITY = ["public", "internal", "personal", "secret"]
VALID_SCOPE = ["single", "bulk", "all"]
VALID_REVERSIBLE = ["yes", "partial", "no"]

BUCKET_AUTO = "auto_candidate"
BUCKET_REVIEW = "review"
BUCKET_BLOCK = "block_recommended"
BUCKET_LABEL = {
    BUCKET_AUTO: "자동 통과 후보",
    BUCKET_REVIEW: "검토 필요",
    BUCKET_BLOCK: "차단 권고",
}

DEFAULT_CONFIG_DATA = {
    "auto_threshold": 30,     # score < 30 → 자동 통과 후보
    "block_threshold": 70,    # score >= 70 → 차단 권고
    "default_ttl_minutes": 60,
    "night_start_hour": 23,   # 심야 구간 시작 (KST, 포함)
    "night_end_hour": 6,      # 심야 구간 종료 (KST, 제외) — 23~6시는 자정을 넘는다
    "rapid_decision_seconds": 30,   # 이보다 빠른 승인은 고무도장 의심 신호
    "streak_warn": 5,               # 연속 승인 경고 기준
    "weights": None,                # None이면 DEFAULT_WEIGHTS 사용
}


def now_dt() -> datetime:
    return datetime.now(KST)


def now_iso(dt: datetime = None) -> str:
    return (dt or now_dt()).isoformat(timespec="seconds")


def parse_iso(s: str):
    """ISO 문자열을 KST 기준 aware datetime으로 변환. 실패 시 None."""
    if not isinstance(s, str) or not s.strip():
        return None
    try:
        dt = datetime.fromisoformat(s.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


def parse_at_arg(s):
    """--at 인자 파싱. None이면 현재 시각, 잘못된 형식이면 None 반환(호출부에서 오류 처리)."""
    if s is None:
        return now_dt()
    return parse_iso(s)


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------
class ConfigError(Exception):
    pass


def load_config(config_path: Path) -> dict:
    cfg = dict(DEFAULT_CONFIG_DATA)
    if config_path.exists():
        try:
            raw = json.loads(config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            raise ConfigError(f"설정 파일을 읽을 수 없습니다: {config_path} ({e})")
        if not isinstance(raw, dict):
            raise ConfigError(f"설정 파일 최상위 값이 객체가 아닙니다: {config_path}")
        for k, v in raw.items():
            cfg[k] = v
    validate_config(cfg)
    return cfg


def validate_config(cfg: dict) -> None:
    for field in ("auto_threshold", "block_threshold"):
        v = cfg.get(field)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ConfigError(f"설정 {field}가 숫자가 아닙니다: {v!r}")
        if not (0 <= v <= 100):
            raise ConfigError(f"설정 {field}는 0~100 사이여야 합니다: {v!r}")
    if cfg["auto_threshold"] >= cfg["block_threshold"]:
        raise ConfigError(
            f"설정 오류: auto_threshold({cfg['auto_threshold']})는 "
            f"block_threshold({cfg['block_threshold']})보다 작아야 합니다.")
    ttl = cfg.get("default_ttl_minutes")
    if not isinstance(ttl, (int, float)) or isinstance(ttl, bool) or ttl <= 0:
        raise ConfigError(f"설정 default_ttl_minutes는 양수여야 합니다: {ttl!r}")
    for field in ("night_start_hour", "night_end_hour"):
        v = cfg.get(field)
        if not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 23):
            raise ConfigError(f"설정 {field}는 0~23 정수여야 합니다: {v!r}")
    weights = cfg.get("weights")
    if weights is not None:
        if not isinstance(weights, dict):
            raise ConfigError("설정 weights가 객체가 아닙니다.")
        for key in ("action", "cost_level", "sensitivity", "scope"):
            sub = weights.get(key)
            if sub is not None and not isinstance(sub, dict):
                raise ConfigError(f"설정 weights.{key}가 객체가 아닙니다.")
            if isinstance(sub, dict):
                for name, val in sub.items():
                    if not isinstance(val, (int, float)) or isinstance(val, bool) or val < 0:
                        raise ConfigError(f"설정 weights.{key}.{name}는 0 이상의 숫자여야 합니다: {val!r}")


def effective_weights(cfg: dict) -> dict:
    """기본 가중치에 설정 덮어쓰기를 얕게 병합한 유효 가중치."""
    w = json.loads(json.dumps(DEFAULT_WEIGHTS))  # 깊은 복사
    override = cfg.get("weights")
    if isinstance(override, dict):
        for key, val in override.items():
            if isinstance(val, dict) and isinstance(w.get(key), dict):
                w[key].update(val)
            else:
                w[key] = val
    return w


def save_config(config_path: Path, cfg: dict) -> None:
    validate_config(cfg)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 위험점수 엔진
# ---------------------------------------------------------------------------
def cost_level_from_krw(krw: float) -> str:
    if krw <= 0:
        return "none"
    if krw < 10000:
        return "low"
    if krw < 100000:
        return "medium"
    return "high"


def compute_risk(req: dict, cfg: dict) -> dict:
    """위험점수와 항목별 근거(breakdown)를 계산한다. 점수는 0~100으로 캡."""
    w = effective_weights(cfg)
    breakdown = []

    def add(factor: str, points: float, reason: str):
        breakdown.append({"factor": factor, "points": points, "reason": reason})

    action = req["action"]
    add("action", w["action"].get(action, 20), f"작업 유형 '{action}'")

    reversible = req["reversible"]
    if reversible == "no":
        add("reversible", w["irreversible"], "되돌릴 수 없는 작업")
    elif reversible == "partial":
        add("reversible", w["reversible_partial"], "부분적으로만 되돌릴 수 있음")
    else:
        add("reversible", 0, "되돌릴 수 있음")

    cost_level = req["cost_level"]
    krw = req.get("cost_krw") or 0
    krw_text = f"{int(krw):,}" if float(krw).is_integer() else f"{krw:,}"
    add("cost", w["cost_level"].get(cost_level, 0),
        f"비용 규모 '{cost_level}'" + (f" ({krw_text}원)" if krw else ""))

    if req["external"]:
        add("external", w["external"], "외부 전송/외부 시스템에 영향")
    else:
        add("external", 0, "외부 전송 없음")

    add("sensitivity", w["sensitivity"].get(req["sensitivity"], 0),
        f"데이터 민감도 '{req['sensitivity']}'")
    add("scope", w["scope"].get(req["scope"], 0), f"영향 범위 '{req['scope']}'")

    target = (req.get("target") or "").strip()
    if not target or target.lower() in ("unknown", "미상", "?"):
        add("target", w["unknown_target"], "대상이 비어 있거나 미상")
    else:
        add("target", 0, f"대상 명시: {target}")

    raw_score = sum(b["points"] for b in breakdown)
    score = max(0, min(100, raw_score))

    # 하드 룰: 점수와 무관하게 최소 버킷을 끌어올리는 조합
    hard_rules = []
    if req["sensitivity"] == "secret" and req["external"]:
        hard_rules.append("비밀(secret) 데이터의 외부 전송은 최소 '검토 필요'")
    if action == "payment" and reversible == "no" and cost_level == "high":
        hard_rules.append("고액·비가역 결제는 최소 '검토 필요'")
    if action == "delete" and req["scope"] == "all" and reversible == "no":
        hard_rules.append("전체 범위 비가역 삭제는 최소 '검토 필요'")

    bucket = route_bucket(score, cfg)
    if hard_rules and bucket == BUCKET_AUTO:
        bucket = BUCKET_REVIEW

    return {
        "score": score,
        "raw_score": raw_score,
        "bucket": bucket,
        "breakdown": breakdown,
        "hard_rules": hard_rules,
    }


def route_bucket(score: float, cfg: dict) -> str:
    """임계값 라우팅: score < auto → 자동 후보, score >= block → 차단 권고, 그 사이 검토."""
    if score < cfg["auto_threshold"]:
        return BUCKET_AUTO
    if score >= cfg["block_threshold"]:
        return BUCKET_BLOCK
    return BUCKET_REVIEW


# ---------------------------------------------------------------------------
# 승인 지문 (fingerprint)
# ---------------------------------------------------------------------------
FINGERPRINT_FIELDS = [
    "title", "action", "target", "detail", "reversible", "cost_level",
    "cost_krw", "external", "sensitivity", "scope", "requester",
]


def normalize_value(v):
    """지문 정규화: 문자열 앞뒤 공백 제거, dict 키 정렬 대상화, 리스트 순서 유지(의미 있음)."""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        return {k: normalize_value(v[k]) for k in sorted(v.keys())}
    if isinstance(v, list):
        return [normalize_value(x) for x in v]
    return v


def canonical_payload(req: dict) -> dict:
    payload = {}
    for field in FINGERPRINT_FIELDS:
        payload[field] = normalize_value(req.get(field, "" if field not in ("cost_krw", "external") else (0 if field == "cost_krw" else False)))
    return payload


def fingerprint_of(req: dict) -> str:
    """정규화된 요청 내용을 SHA-256 해시로 만든 승인 지문."""
    canon = canonical_payload(req)
    text = json.dumps(canon, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fingerprint_of_payload_dict(payload: dict) -> str:
    """임의의 실행 페이로드 dict에서 지문 필드만 골라 해시한다 (키 순서·공백 무관)."""
    req = {}
    for field in FINGERPRINT_FIELDS:
        if field in payload:
            req[field] = payload[field]
        elif field == "cost_krw":
            req[field] = 0
        elif field == "external":
            req[field] = False
        else:
            req[field] = ""
    return fingerprint_of(req)


# ---------------------------------------------------------------------------
# 데이터 저장소 (검증 포함)
# ---------------------------------------------------------------------------
def _db_fail(db_path: Path, reason: str):
    print(f"오류: 데이터가 손상됐습니다: {db_path} ({reason})", file=sys.stderr)
    sys.exit(1)


def _validate_db(data, db_path: Path) -> None:
    """DB 구조·지문 무결성을 검증한다.

    저장된 지문이 요청 내용에서 다시 계산한 지문과 다르면 변조/손상으로 보고
    거부한다. 승인 지문이 승인 기록과 어긋나는 경우도 거부한다.
    """
    if not isinstance(data, dict):
        _db_fail(db_path, "최상위 값이 객체가 아님")
    if "requests" not in data or "next_id" not in data:
        _db_fail(db_path, "requests/next_id 필드 누락")
    requests, next_id = data["requests"], data["next_id"]
    if not isinstance(requests, list):
        _db_fail(db_path, "requests가 리스트가 아님")
    if not isinstance(next_id, int) or isinstance(next_id, bool) or next_id < 1:
        _db_fail(db_path, "next_id가 1 이상의 정수가 아님")
    seen = set()
    for idx, r in enumerate(requests):
        if not isinstance(r, dict):
            _db_fail(db_path, f"requests[{idx}]가 객체가 아님")
        for field in ["id", "status", "risk", "fingerprint", "decision",
                      "created_at", "updated_at", *FINGERPRINT_FIELDS]:
            if field not in r:
                _db_fail(db_path, f"requests[{idx}]에 {field} 필드 누락")
        if not isinstance(r["id"], int) or isinstance(r["id"], bool) or r["id"] < 1:
            _db_fail(db_path, f"requests[{idx}]의 id가 1 이상의 정수가 아님")
        if r["id"] in seen:
            _db_fail(db_path, f"요청 ID {r['id']} 중복")
        seen.add(r["id"])
        if r["status"] not in ("pending", "approved", "rejected"):
            _db_fail(db_path, f"요청 {r['id']}의 status 값 오류: {r['status']!r}")
        if r["action"] not in VALID_ACTIONS:
            _db_fail(db_path, f"요청 {r['id']}의 action 값 오류: {r['action']!r}")
        if r["reversible"] not in VALID_REVERSIBLE:
            _db_fail(db_path, f"요청 {r['id']}의 reversible 값 오류: {r['reversible']!r}")
        if r["cost_level"] not in VALID_COST_LEVELS:
            _db_fail(db_path, f"요청 {r['id']}의 cost_level 값 오류: {r['cost_level']!r}")
        if r["sensitivity"] not in VALID_SENSITIVITY:
            _db_fail(db_path, f"요청 {r['id']}의 sensitivity 값 오류: {r['sensitivity']!r}")
        if r["scope"] not in VALID_SCOPE:
            _db_fail(db_path, f"요청 {r['id']}의 scope 값 오류: {r['scope']!r}")
        if not isinstance(r["external"], bool):
            _db_fail(db_path, f"요청 {r['id']}의 external이 불리언이 아님")
        if not isinstance(r["cost_krw"], (int, float)) or isinstance(r["cost_krw"], bool) or r["cost_krw"] < 0:
            _db_fail(db_path, f"요청 {r['id']}의 cost_krw 값 오류: {r['cost_krw']!r}")
        if not isinstance(r["title"], str) or not r["title"].strip():
            _db_fail(db_path, f"요청 {r['id']}의 제목이 비어 있음")
        risk = r["risk"]
        if not isinstance(risk, dict) or "score" not in risk or "bucket" not in risk:
            _db_fail(db_path, f"요청 {r['id']}의 risk 구조 오류")
        if risk["bucket"] not in BUCKET_LABEL:
            _db_fail(db_path, f"요청 {r['id']}의 bucket 값 오류: {risk['bucket']!r}")
        # 지문 무결성: 저장 지문 == 내용에서 재계산한 지문
        if r["fingerprint"] != fingerprint_of(r):
            _db_fail(db_path, f"요청 {r['id']}의 지문이 내용과 일치하지 않음 (변조/손상 의심)")
        dec = r["decision"]
        if r["status"] == "pending":
            if dec is not None:
                _db_fail(db_path, f"요청 {r['id']}는 대기 상태인데 결정 기록이 있음")
        else:
            if not isinstance(dec, dict):
                _db_fail(db_path, f"요청 {r['id']}의 결정 기록이 없음")
            for field in ["decision", "by", "at", "note", "fingerprint", "expires_at"]:
                if field not in dec:
                    _db_fail(db_path, f"요청 {r['id']} 결정 기록에 {field} 필드 누락")
            if dec["decision"] not in ("approve", "reject"):
                _db_fail(db_path, f"요청 {r['id']} 결정 값 오류: {dec['decision']!r}")
            if (r["status"] == "approved") != (dec["decision"] == "approve"):
                _db_fail(db_path, f"요청 {r['id']}의 상태와 결정이 어긋남")
            if not str(dec["by"]).strip():
                _db_fail(db_path, f"요청 {r['id']} 결정에 결정자(by)가 없음")
            if parse_iso(dec["at"]) is None:
                _db_fail(db_path, f"요청 {r['id']} 결정 시각 형식 오류: {dec['at']!r}")
            if dec["fingerprint"] != r["fingerprint"]:
                _db_fail(db_path, f"요청 {r['id']}의 승인 지문이 요청 지문과 다름 (변조 의심)")
            if dec["decision"] == "approve" and parse_iso(dec["expires_at"]) is None:
                _db_fail(db_path, f"요청 {r['id']} 승인 만료 시각 형식 오류: {dec['expires_at']!r}")
    if seen and next_id <= max(seen):
        _db_fail(db_path, f"next_id({next_id})가 기존 최대 ID({max(seen)})보다 큼이 아님")


def load_db(db_path: Path) -> dict:
    if not db_path.exists():
        return {"next_id": 1, "requests": []}
    try:
        data = json.loads(db_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"오류: JSON 파일을 읽을 수 없습니다: {db_path} ({e})", file=sys.stderr)
        sys.exit(1)
    except OSError as e:
        print(f"오류: 데이터 파일을 읽을 수 없습니다: {db_path} ({e})", file=sys.stderr)
        sys.exit(1)
    _validate_db(data, db_path)
    return data


def save_db(db_path: Path, data: dict) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def find_request(data: dict, req_id: int):
    for r in data["requests"]:
        if r["id"] == req_id:
            return r
    return None


# ---------------------------------------------------------------------------
# 기존 도구 연동 (읽기 전용 참조 검증)
# ---------------------------------------------------------------------------
def check_mission_ref(mission_id: int):
    """mission_gate 데이터에서 임무 존재 확인. (존재여부, 설명) 반환. 파일 없으면 (None, 사유)."""
    path = OPS_DATA_DIR / "missions.json"
    if not path.exists():
        return None, f"임무 데이터 파일이 없어 참조를 확인할 수 없음: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for m in data.get("missions", []):
            if m.get("id") == mission_id:
                return True, f"임무 [{mission_id}] {m.get('title', '')}"
    except (json.JSONDecodeError, OSError) as e:
        return None, f"임무 데이터를 읽을 수 없음: {e}"
    return False, f"임무 [{mission_id}]를 찾을 수 없음"


def check_agenda_ref(agenda_id: int):
    path = OPS_DATA_DIR / "agenda.json"
    if not path.exists():
        return None, f"안건 데이터 파일이 없어 참조를 확인할 수 없음: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for it in data.get("items", []):
            if it.get("id") == agenda_id:
                return True, f"안건 [{agenda_id}] {it.get('title', '')}"
    except (json.JSONDecodeError, OSError) as e:
        return None, f"안건 데이터를 읽을 수 없음: {e}"
    return False, f"안건 [{agenda_id}]를 찾을 수 없음"


# ---------------------------------------------------------------------------
# 피로 지표
# ---------------------------------------------------------------------------
def is_night(dt: datetime, cfg: dict) -> bool:
    start, end = cfg["night_start_hour"], cfg["night_end_hour"]
    h = dt.hour
    if start <= end:  # 자정을 넘지 않는 구간
        return start <= h < end
    return h >= start or h < end  # 자정을 넘는 구간 (예: 23~6)


def compute_fatigue(requests: list, cfg: dict) -> dict:
    decided = [r for r in requests if r["status"] in ("approved", "rejected")]
    approved = [r for r in decided if r["status"] == "approved"]
    rejected = [r for r in decided if r["status"] == "rejected"]

    total_decided = len(decided)
    approval_rate = (len(approved) / total_decided) if total_decided else 0.0

    night_approved = []
    rapid = []
    high_risk_approved = []
    decision_times = []
    for r in approved:
        dec_at = parse_iso(r["decision"]["at"])
        created_at = parse_iso(r["created_at"])
        if dec_at and is_night(dec_at, cfg):
            night_approved.append(r)
        if dec_at and created_at:
            secs = (dec_at - created_at).total_seconds()
            decision_times.append(secs)
            if 0 <= secs <= cfg["rapid_decision_seconds"]:
                rapid.append(r)
        if r["risk"]["bucket"] in (BUCKET_REVIEW, BUCKET_BLOCK):
            high_risk_approved.append(r)

    night_ratio = (len(night_approved) / len(approved)) if approved else 0.0
    rapid_ratio = (len(rapid) / len(approved)) if approved else 0.0
    high_risk_ratio = (len(high_risk_approved) / len(approved)) if approved else 0.0

    # 연속 승인 패턴: 결정 시각 순으로 정렬해 승인 연속 구간(streak) 계산
    ordered = sorted(decided, key=lambda r: (parse_iso(r["decision"]["at"]) or now_dt(), r["id"]))
    longest_streak = 0
    current_streak = 0
    streaks = []
    for r in ordered:
        if r["status"] == "approved":
            current_streak += 1
            longest_streak = max(longest_streak, current_streak)
        else:
            if current_streak:
                streaks.append(current_streak)
            current_streak = 0
    if current_streak:
        streaks.append(current_streak)

    # 같은 분(minute) 안에 몰린 승인 버스트
    minute_counts = {}
    for r in approved:
        dec_at = parse_iso(r["decision"]["at"])
        if dec_at:
            key = dec_at.strftime("%Y-%m-%dT%H:%M")
            minute_counts[key] = minute_counts.get(key, 0) + 1
    max_burst = max(minute_counts.values()) if minute_counts else 0

    decision_times_sorted = sorted(decision_times)
    median_decision = None
    if decision_times_sorted:
        n = len(decision_times_sorted)
        median_decision = (decision_times_sorted[n // 2] if n % 2 == 1
                           else (decision_times_sorted[n // 2 - 1] + decision_times_sorted[n // 2]) / 2)

    # 피로 점수 (0~100): 고무도장화 신호 가중 합산
    signals = []
    fatigue = 0.0
    if total_decided >= 5 and approval_rate >= 0.9:
        fatigue += 25
        signals.append(f"승인율 {approval_rate:.0%} — 거부가 거의 없어 검토가 형식화됐을 가능성")
    elif total_decided >= 5 and approval_rate >= 0.8:
        fatigue += 12
        signals.append(f"승인율 {approval_rate:.0%} — 높은 편")
    if approved and night_ratio >= 0.3:
        fatigue += 20
        signals.append(f"심야 승인 비율 {night_ratio:.0%} — 피로한 시간대 결정 집중")
    elif approved and night_ratio >= 0.15:
        fatigue += 10
        signals.append(f"심야 승인 비율 {night_ratio:.0%}")
    if longest_streak >= cfg["streak_warn"]:
        fatigue += 20
        signals.append(f"최장 연속 승인 {longest_streak}건 — 중간 검토 없이 이어진 승인 구간")
    if approved and rapid_ratio >= 0.4:
        fatigue += 20
        signals.append(f"요청 후 {cfg['rapid_decision_seconds']}초 이내 승인 비율 {rapid_ratio:.0%} — 고무도장 의심")
    elif approved and rapid_ratio >= 0.2:
        fatigue += 10
        signals.append(f"빠른 승인 비율 {rapid_ratio:.0%}")
    if max_burst >= 4:
        fatigue += 10
        signals.append(f"같은 분에 승인 {max_burst}건 몰림 — 일괄 처리 패턴")
    if approved and high_risk_ratio >= 0.3:
        fatigue += 5
        signals.append(f"고위험(검토 필요/차단 권고) 승인 비율 {high_risk_ratio:.0%}")

    fatigue = max(0, min(100, fatigue))
    if fatigue >= 60:
        level = "높음"
    elif fatigue >= 30:
        level = "주의"
    else:
        level = "낮음"

    return {
        "total_requests": len(requests),
        "decided": total_decided,
        "approved": len(approved),
        "rejected": len(rejected),
        "pending": len([r for r in requests if r["status"] == "pending"]),
        "approval_rate": round(approval_rate, 4),
        "night_approved": len(night_approved),
        "night_ratio": round(night_ratio, 4),
        "night_window": f"{cfg['night_start_hour']}시~{cfg['night_end_hour']}시 (KST)",
        "longest_approval_streak": longest_streak,
        "approval_streaks": streaks,
        "rapid_approved": len(rapid),
        "rapid_ratio": round(rapid_ratio, 4),
        "rapid_threshold_seconds": cfg["rapid_decision_seconds"],
        "median_decision_seconds": median_decision,
        "max_same_minute_burst": max_burst,
        "high_risk_approved": len(high_risk_approved),
        "high_risk_ratio": round(high_risk_ratio, 4),
        "fatigue_score": fatigue,
        "fatigue_level": level,
        "signals": signals,
    }


def build_fatigue_report(stats: dict, cfg: dict) -> str:
    lines = []
    lines.append("# 승인 피로 지표 리포트")
    lines.append("")
    lines.append(f"> 승인 피로 가드 (전처리 계층 — 실제 승인을 대신하지 않음) | 생성 시각: {now_iso()}")
    lines.append("")
    lines.append("## 요약")
    lines.append("")
    lines.append(f"- 전체 요청: {stats['total_requests']}건 (결정 완료 {stats['decided']} · 대기 {stats['pending']})")
    lines.append(f"- 승인 {stats['approved']}건 / 거부 {stats['rejected']}건 — **승인율 {stats['approval_rate']:.1%}**")
    lines.append(f"- **피로 점수: {stats['fatigue_score']:.0f}/100 ({stats['fatigue_level']})**")
    lines.append("")
    lines.append("## 고무도장화 신호 지표")
    lines.append("")
    lines.append("| 지표 | 값 | 비고 |")
    lines.append("|---|---|---|")
    lines.append(f"| 승인율 | {stats['approval_rate']:.1%} | 결정 {stats['decided']}건 기준 |")
    lines.append(f"| 심야 승인 비율 | {stats['night_ratio']:.1%} ({stats['night_approved']}/{stats['approved']}) | 심야 구간 {stats['night_window']} |")
    lines.append(f"| 최장 연속 승인 | {stats['longest_approval_streak']}건 | 연속 구간: {stats['approval_streaks'] or '없음'} |")
    lines.append(f"| 빠른 승인 비율 | {stats['rapid_ratio']:.1%} ({stats['rapid_approved']}/{stats['approved']}) | 요청 후 {stats['rapid_threshold_seconds']}초 이내 |")
    med = stats["median_decision_seconds"]
    lines.append(f"| 결정 소요 중앙값 | {med:.0f}초 |" if med is not None else "| 결정 소요 중앙값 | - |")
    lines.append(f"| 같은 분 최대 승인 몰림 | {stats['max_same_minute_burst']}건 |")
    lines.append(f"| 고위험 승인 비율 | {stats['high_risk_ratio']:.1%} ({stats['high_risk_approved']}/{stats['approved']}) | 검토 필요/차단 권고 버킷 |")
    lines.append("")
    lines.append("## 신호 해석")
    lines.append("")
    if stats["signals"]:
        for s in stats["signals"]:
            lines.append(f"- {s}")
    else:
        lines.append("- 뚜렷한 고무도장화 신호 없음")
    lines.append("")
    lines.append("## 권고")
    lines.append("")
    if stats["fatigue_level"] == "높음":
        lines.append("- 심야·연속 승인을 줄이고, 고위험 요청은 다음 날 재검토로 미루는 것을 권고한다.")
        lines.append("- 차단 권고 버킷은 승인 전에 근거를 한 줄로 남기는 습관을 권고한다.")
    elif stats["fatigue_level"] == "주의":
        lines.append("- 연속 승인 구간에서는 중간에 한 번 멈춰 지문·위험 근거를 확인하는 것을 권고한다.")
    else:
        lines.append("- 현재 패턴은 건강한 편이다. 지문 검증(verify) 습관만 유지하면 된다.")
    lines.append("")
    lines.append("---")
    lines.append("이 리포트는 전처리 계층의 분류·경고일 뿐, 실제 승인 판단은 Muse 승인 카드와 사용자가 한다.")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 명령 구현
# ---------------------------------------------------------------------------
def get_config_or_exit(args) -> dict:
    try:
        return load_config(Path(args.config))
    except ConfigError as e:
        print(f"오류: {e}", file=sys.stderr)
        sys.exit(1)


def print_assessment(r: dict):
    risk = r["risk"]
    print(f"승인 요청 [{r['id']}] {r['title']}")
    print(f"위험점수: {risk['score']:.0f}/100 → 버킷: {BUCKET_LABEL[risk['bucket']]} ({risk['bucket']})")
    print("위험 근거:")
    for b in risk["breakdown"]:
        print(f"  +{b['points']:.0f} {b['factor']}: {b['reason']}")
    for rule in risk.get("hard_rules", []):
        print(f"  ! 하드 룰: {rule}")
    print(f"승인 지문: {r['fingerprint']}")
    print(f"상태: {r['status']} (결정 전 — 실제 승인은 Muse 승인 카드에서)")
    if r.get("mission_ref"):
        print(f"연동 참조: {r['mission_ref']}")
    if r.get("agenda_ref"):
        print(f"연동 참조: {r['agenda_ref']}")


def cmd_assess(args) -> int:
    cfg = get_config_or_exit(args)
    # 임계값 CLI 덮어쓰기 (설정 파일은 바꾸지 않음)
    if args.auto_threshold is not None:
        cfg["auto_threshold"] = args.auto_threshold
    if args.block_threshold is not None:
        cfg["block_threshold"] = args.block_threshold
    try:
        validate_config(cfg)
    except ConfigError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    title = (args.title or "").strip()
    if not title:
        print("오류: 요청 제목이 비어 있습니다.", file=sys.stderr)
        return 1
    if args.cost_krw is not None and args.cost_krw < 0:
        print(f"오류: 비용은 음수일 수 없습니다: {args.cost_krw}", file=sys.stderr)
        return 1
    at = parse_at_arg(args.at)
    if at is None:
        print(f"오류: --at 시각 형식이 올바르지 않습니다: {args.at!r} (ISO 형식)", file=sys.stderr)
        return 1

    cost_krw = args.cost_krw if args.cost_krw is not None else 0
    cost_level = args.cost_level or cost_level_from_krw(cost_krw)
    if args.cost_level and args.cost_krw is not None and args.cost_level != cost_level_from_krw(cost_krw):
        # 명시된 cost_level을 우선하되 불일치는 알린다
        print(f"알림: --cost-level {args.cost_level}이(가) 금액 기준({cost_level_from_krw(cost_krw)})과 달라 명시값을 사용합니다.", file=sys.stderr)

    # --reversible(플래그)/--irreversible/--partial/--reversibility(값) 모두 지원
    if args.reversibility:
        reversible = args.reversibility
    elif args.irreversible:
        reversible = "no"
    elif args.partial:
        reversible = "partial"
    else:
        reversible = "yes"

    req = {
        "title": title,
        "action": args.action,
        "target": (args.target or "").strip(),
        "detail": (args.detail or "").strip(),
        "reversible": reversible,
        "cost_level": cost_level,
        "cost_krw": cost_krw,
        "external": bool(args.external),
        "sensitivity": args.sensitivity,
        "scope": args.scope,
        "requester": (args.requester or "").strip(),
    }

    mission_ref = ""
    agenda_ref = ""
    if args.mission_id is not None:
        ok, desc = check_mission_ref(args.mission_id)
        if ok is False:
            print(f"오류: 연동 참조 실패 — {desc}", file=sys.stderr)
            return 1
        mission_ref = desc if ok else f"임무 [{args.mission_id}] (확인 불가: {desc})"
    if args.agenda_id is not None:
        ok, desc = check_agenda_ref(args.agenda_id)
        if ok is False:
            print(f"오류: 연동 참조 실패 — {desc}", file=sys.stderr)
            return 1
        agenda_ref = desc if ok else f"안건 [{args.agenda_id}] (확인 불가: {desc})"

    risk = compute_risk(req, cfg)
    db_path = Path(args.db)
    data = load_db(db_path)
    record = {
        "id": data["next_id"],
        **req,
        "risk": risk,
        "fingerprint": fingerprint_of(req),
        "status": "pending",
        "decision": None,
        "mission_id": args.mission_id,
        "agenda_id": args.agenda_id,
        "mission_ref": mission_ref,
        "agenda_ref": agenda_ref,
        "thresholds": {"auto": cfg["auto_threshold"], "block": cfg["block_threshold"]},
        "created_at": now_iso(at),
        "updated_at": now_iso(at),
    }
    data["next_id"] += 1
    data["requests"].append(record)
    save_db(db_path, data)

    if args.json:
        print(json.dumps(record, ensure_ascii=False, indent=2))
    else:
        print_assessment(record)

    return {BUCKET_AUTO: 0, BUCKET_REVIEW: 3, BUCKET_BLOCK: 4}[risk["bucket"]]


def cmd_list(args) -> int:
    data = load_db(Path(args.db))
    items = list(data["requests"])
    if args.bucket:
        items = [r for r in items if r["risk"]["bucket"] == args.bucket]
    if args.status:
        items = [r for r in items if r["status"] == args.status]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("표시할 승인 요청이 없습니다.")
        return 0
    print(f"승인 요청 {len(items)}건 (전체 {len(data['requests'])}건 중)")
    for r in items:
        print(f"[{r['id']}] [{r['status']}] [{BUCKET_LABEL[r['risk']['bucket']]} {r['risk']['score']:.0f}점] "
              f"{r['title']} | {r['action']} → {r['target'] or '(대상 미상)'} | 지문 {r['fingerprint'][:12]}…")
    return 0


def cmd_show(args) -> int:
    data = load_db(Path(args.db))
    r = find_request(data, args.id)
    if r is None:
        print(f"오류: ID {args.id}인 승인 요청을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    print_assessment(r)
    print(f"생성: {r['created_at']} | 요청자: {r['requester'] or '-'}")
    print(f"맥락: 되돌리기={r['reversible']}, 비용={r['cost_level']}({r['cost_krw']:,}원), "
          f"외부전송={'예' if r['external'] else '아니오'}, 민감도={r['sensitivity']}, 범위={r['scope']}")
    if r.get("detail"):
        print(f"상세: {r['detail']}")
    if r["decision"]:
        d = r["decision"]
        print(f"결정: {d['decision']} by {d['by']} at {d['at']}"
              + (f" | 만료: {d['expires_at']}" if d["decision"] == "approve" else "")
              + (f" | 메모: {d['note']}" if d.get("note") else ""))
    return 0


def cmd_decide(args) -> int:
    cfg = get_config_or_exit(args)
    by = (args.by or "").strip()
    if not by:
        print("오류: 결정자(--by)를 지정하세요. 결정자 없는 기록은 허용하지 않습니다.", file=sys.stderr)
        return 1
    ttl = args.ttl_minutes if args.ttl_minutes is not None else cfg["default_ttl_minutes"]
    if ttl <= 0:
        print(f"오류: 유효기간(--ttl-minutes)은 양수여야 합니다: {ttl}", file=sys.stderr)
        return 1
    at = parse_at_arg(args.at)
    if at is None:
        print(f"오류: --at 시각 형식이 올바르지 않습니다: {args.at!r} (ISO 형식)", file=sys.stderr)
        return 1
    db_path = Path(args.db)
    data = load_db(db_path)
    r = find_request(data, args.id)
    if r is None:
        print(f"오류: ID {args.id}인 승인 요청을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    if r["status"] != "pending":
        print(f"오류: 요청 [{args.id}]은 이미 결정됐습니다 (상태: {r['status']}). 재결정은 허용하지 않습니다.", file=sys.stderr)
        return 1
    created = parse_iso(r["created_at"])
    if created and at < created:
        print(f"오류: 결정 시각({now_iso(at)})이 요청 생성 시각({r['created_at']})보다 앞섭니다.", file=sys.stderr)
        return 1

    expires_at = ""
    if args.decision == "approve":
        expires_at = now_iso(at + timedelta(minutes=ttl))
    r["decision"] = {
        "decision": args.decision,
        "by": by,
        "at": now_iso(at),
        "note": (args.note or "").strip(),
        "fingerprint": r["fingerprint"],   # 승인 시점 지문 고정
        "expires_at": expires_at,
        "ttl_minutes": ttl if args.decision == "approve" else 0,
    }
    r["status"] = "approved" if args.decision == "approve" else "rejected"
    r["updated_at"] = now_iso(at)
    save_db(db_path, data)
    if args.decision == "approve":
        print(f"승인 기록 완료: 요청 [{r['id']}] {r['title']} (결정자: {by}, 만료: {expires_at})")
        print(f"승인 지문: {r['fingerprint']}")
        print("주의: 이 기록은 전처리 계층의 지문 고정일 뿐, 실제 실행 승인은 Muse 승인 카드에서 이뤄집니다.")
    else:
        print(f"거부 기록 완료: 요청 [{r['id']}] {r['title']} (결정자: {by})")
    return 0


def load_exec_payload(args):
    """실행 요청 페이로드 로드. --exec-json 파일 또는 --exec-detail 등 개별 덮어쓰기 지원."""
    payload = None
    if args.exec_json:
        p = Path(args.exec_json)
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"오류: 실행 페이로드 파일을 읽을 수 없습니다: {p} ({e})", file=sys.stderr)
            return None
        if not isinstance(payload, dict):
            print(f"오류: 실행 페이로드는 JSON 객체여야 합니다: {p}", file=sys.stderr)
            return None
    return payload


def cmd_verify(args) -> int:
    data = load_db(Path(args.db))
    r = find_request(data, args.id)
    if r is None:
        print(f"오류: ID {args.id}인 승인 요청을 찾을 수 없습니다.", file=sys.stderr)
        return 1
    at = parse_at_arg(args.at)
    if at is None:
        print(f"오류: --at 시각 형식이 올바르지 않습니다: {args.at!r} (ISO 형식)", file=sys.stderr)
        return 1
    if r["status"] == "pending":
        print(f"검증 실패: 요청 [{args.id}]은 아직 승인되지 않았습니다 (대기 상태).")
        return 1
    if r["status"] == "rejected":
        print(f"검증 실패: 요청 [{args.id}]은 거부된 요청입니다.")
        return 1

    approved_fp = r["decision"]["fingerprint"]
    expires_at = parse_iso(r["decision"]["expires_at"])

    # 실행 요청 지문 계산
    payload = load_exec_payload(args)
    if args.exec_json and payload is None:
        return 1
    if payload is not None:
        exec_fp = fingerprint_of_payload_dict(payload)
        exec_desc = f"실행 페이로드 파일 {args.exec_json}"
    elif args.exec_fingerprint:
        exec_fp = args.exec_fingerprint.strip().lower()
        exec_desc = "직접 지정한 실행 지문"
    else:
        # 실행 페이로드 미지정 시 저장된 요청 내용 자체로 검증 (지문 자체 점검)
        exec_fp = fingerprint_of(r)
        exec_desc = "저장된 요청 내용"

    if exec_fp != approved_fp:
        print(f"지문 이탈(drift) 감지: 요청 [{args.id}] {r['title']}")
        print(f"  승인 지문: {approved_fp}")
        print(f"  실행 지문: {exec_fp} ({exec_desc})")
        print("  승인받은 내용과 실행하려는 내용이 다릅니다. 재승인이 필요합니다.")
        return 5
    if expires_at is not None and at > expires_at:
        print(f"승인 만료(expired): 요청 [{args.id}] {r['title']}")
        print(f"  승인 지문: {approved_fp} (실행 지문과 일치)")
        print(f"  만료 시각: {r['decision']['expires_at']} | 검증 시각: {now_iso(at)}")
        print("  유효기간이 지났습니다. 재승인이 필요합니다.")
        return 6
    print(f"검증 통과: 요청 [{args.id}] {r['title']} — 지문 일치, 유효기간 내")
    print(f"  지문: {approved_fp} | 만료: {r['decision']['expires_at']}")
    return 0


def cmd_fingerprint(args) -> int:
    """JSON 파일의 승인 지문을 계산해 출력한다 (실행 페이로드 준비용)."""
    p = Path(args.file)
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        print(f"오류: 파일을 읽을 수 없습니다: {p} ({e})", file=sys.stderr)
        return 1
    if not isinstance(payload, dict):
        print(f"오류: JSON 객체 파일이 필요합니다: {p}", file=sys.stderr)
        return 1
    print(fingerprint_of_payload_dict(payload))
    return 0


def cmd_fatigue(args) -> int:
    cfg = get_config_or_exit(args)
    data = load_db(Path(args.db))
    stats = compute_fatigue(data["requests"], cfg)
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0
    md = build_fatigue_report(stats, cfg)
    if args.stdout:
        print(md)
        return 0
    out_path = Path(args.out) if args.out else (DEFAULT_REPORT_DIR / f"fatigue-{datetime.now(KST).strftime('%Y-%m-%d')}.md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(f"피로 지표 리포트 생성 완료: {out_path}")
    print(f"승인율 {stats['approval_rate']:.1%} | 심야 승인 {stats['night_ratio']:.1%} | "
          f"최장 연속 승인 {stats['longest_approval_streak']}건 | 피로 점수 {stats['fatigue_score']:.0f}/100 ({stats['fatigue_level']})")
    return 0


def cmd_config(args) -> int:
    config_path = Path(args.config)
    cfg = get_config_or_exit(args)
    if args.config_command == "show":
        shown = dict(cfg)
        shown["effective_weights"] = effective_weights(cfg)
        print(json.dumps(shown, ensure_ascii=False, indent=2))
        return 0
    # set
    changed = []
    if args.auto_threshold is not None:
        cfg["auto_threshold"] = args.auto_threshold; changed.append("auto_threshold")
    if args.block_threshold is not None:
        cfg["block_threshold"] = args.block_threshold; changed.append("block_threshold")
    if args.ttl_minutes is not None:
        cfg["default_ttl_minutes"] = args.ttl_minutes; changed.append("default_ttl_minutes")
    if args.night_start is not None:
        cfg["night_start_hour"] = args.night_start; changed.append("night_start_hour")
    if args.night_end is not None:
        cfg["night_end_hour"] = args.night_end; changed.append("night_end_hour")
    if not changed:
        print("오류: 변경할 설정 옵션을 지정하세요.", file=sys.stderr)
        return 1
    try:
        save_config(config_path, cfg)
    except ConfigError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    print(f"설정 저장 완료: {config_path} ({', '.join(changed)})")
    print(f"자동 통과 후보: 점수 < {cfg['auto_threshold']} | 차단 권고: 점수 >= {cfg['block_threshold']} | 기본 유효기간 {cfg['default_ttl_minutes']}분")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="approval_guard.py",
        description="승인 피로 가드 — 전처리 계층 (Muse 승인 시스템을 우회하지 않으며 실제 승인을 대신하지 않음)")
    p.add_argument("--db", default=str(DEFAULT_DB), help=f"JSON 데이터 파일 경로 (기본값: {DEFAULT_DB})")
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help=f"설정 파일 경로 (기본값: {DEFAULT_CONFIG})")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("assess", help="승인 요청 위험점수 계산·버킷 라우팅·지문 발급 (종료: 0 자동후보/3 검토/4 차단권고)")
    s.add_argument("--title", required=True, help="요청 제목")
    s.add_argument("--action", choices=VALID_ACTIONS, required=True, help="작업 유형")
    s.add_argument("--target", default="", help="대상 (파일·수신자·서비스 등)")
    s.add_argument("--detail", default="", help="상세 내용 (지문에 포함됨)")
    rev = s.add_mutually_exclusive_group()
    rev.add_argument("--reversible", action="store_true", help="되돌릴 수 있음 (기본값)")
    rev.add_argument("--irreversible", action="store_true", help="되돌릴 수 없음")
    rev.add_argument("--partial", action="store_true", help="부분적으로 되돌릴 수 있음")
    rev.add_argument("--reversibility", choices=VALID_REVERSIBLE, default=None, help="되돌리기 가능 여부 값 지정 yes|partial|no")
    s.add_argument("--cost-level", choices=VALID_COST_LEVELS, default=None, help="비용 규모 (미지정 시 금액에서 산정)")
    s.add_argument("--cost-krw", type=float, default=None, help="비용 금액(원)")
    s.add_argument("--external", action="store_true", help="외부 전송/외부 시스템 영향 있음")
    s.add_argument("--sensitivity", choices=VALID_SENSITIVITY, default="internal", help="데이터 민감도")
    s.add_argument("--scope", choices=VALID_SCOPE, default="single", help="영향 범위")
    s.add_argument("--requester", default="", help="요청자")
    s.add_argument("--mission-id", type=int, default=None, help="연동 임무 ID (mission_gate, 읽기 전용 참조)")
    s.add_argument("--agenda-id", type=int, default=None, help="연동 안건 ID (agenda_tracker, 읽기 전용 참조)")
    s.add_argument("--auto-threshold", type=float, default=None, help="이번 평가만 자동 후보 임계값 덮어쓰기")
    s.add_argument("--block-threshold", type=float, default=None, help="이번 평가만 차단 권고 임계값 덮어쓰기")
    s.add_argument("--at", default=None, help="요청 시각 ISO (테스트용, 기본 현재 KST)")
    s.add_argument("--json", action="store_true", help="JSON 출력")
    s.set_defaults(func=cmd_assess)

    s = sub.add_parser("list", help="승인 요청 목록")
    s.add_argument("--bucket", choices=sorted(BUCKET_LABEL.keys()), default=None)
    s.add_argument("--status", choices=["pending", "approved", "rejected"], default=None)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("show", help="승인 요청 상세")
    s.add_argument("id", type=int)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("decide", help="승인/거부 결정 기록 (전처리 계층의 지문 고정 — 실제 승인 아님)")
    s.add_argument("id", type=int)
    s.add_argument("--decision", choices=["approve", "reject"], required=True)
    s.add_argument("--by", default="", help="결정자 (필수)")
    s.add_argument("--note", default="", help="결정 메모")
    s.add_argument("--ttl-minutes", type=float, default=None, help="승인 유효기간(분), 기본 설정값")
    s.add_argument("--at", default=None, help="결정 시각 ISO (테스트용)")
    s.set_defaults(func=cmd_decide)

    s = sub.add_parser("verify", help="실행 전 지문·만료 검증 (0 통과/5 이탈/6 만료/1 오류)")
    s.add_argument("id", type=int)
    s.add_argument("--exec-json", default=None, help="실제 실행 요청 페이로드 JSON 파일")
    s.add_argument("--exec-fingerprint", default=None, help="실제 실행 요청 지문 직접 지정")
    s.add_argument("--at", default=None, help="검증 시각 ISO (테스트용)")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("fingerprint", help="JSON 페이로드 파일의 승인 지문 계산")
    s.add_argument("file", help="JSON 파일 경로")
    s.set_defaults(func=cmd_fingerprint)

    s = sub.add_parser("fatigue", help="승인 피로 지표 리포트 생성")
    s.add_argument("--out", default=None, help="출력 파일 경로")
    s.add_argument("--stdout", action="store_true", help="파일 대신 화면 출력")
    s.add_argument("--json", action="store_true", help="JSON 통계 출력")
    s.set_defaults(func=cmd_fatigue)

    s = sub.add_parser("config", help="임계값 등 설정 조회·변경")
    cfg_sub = s.add_subparsers(dest="config_command", required=True)
    cs = cfg_sub.add_parser("show", help="현재 설정 조회")
    cs.set_defaults(func=cmd_config)
    cs = cfg_sub.add_parser("set", help="설정 변경")
    cs.add_argument("--auto-threshold", type=float, default=None)
    cs.add_argument("--block-threshold", type=float, default=None)
    cs.add_argument("--ttl-minutes", type=float, default=None)
    cs.add_argument("--night-start", type=int, default=None)
    cs.add_argument("--night-end", type=int, default=None)
    cs.set_defaults(func=cmd_config)
    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
