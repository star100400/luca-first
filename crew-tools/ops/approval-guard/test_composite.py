#!/usr/bin/env python3
"""
test_composite.py — 승인 피로 가드 강화 검수 복합 테스트

강화 검수 프로토콜: 테스트 변수 10가지를 하나의 복합 문제로 만들어
한 번에 전부 검증한다. 하나라도 실패하면 기능 강화 후 전체를 재검사한다.
실데이터(data/)는 건드리지 않는다 (임시 분리 DB/설정 사용, 종료 시
실데이터 무오염 해시 검사 포함).

변수 목록:
  V1  저위험 자동 후보 라우팅 — 점수·근거 합산 정확성, 종료 코드 0
  V2  고위험 차단 권고 라우팅 — 비가역+고액결제+비밀+외부전송, 하드 룰, 종료 코드 4
  V3  임계값 설정 가능성 — 경계값(=임계값) 판정, CLI/설정 파일 덮어쓰기, 잘못된 임계값 거부
  V4  지문 결정성 — 키 순서·공백 무관 동일 지문, 내용 변경 시 지문 변경, 유니코드 처리
  V5  지문 이탈 감지 — 승인 후 실행 페이로드 변조 시 drift(종료 5), 원본은 통과
  V6  지문 만료 처리 — 유효기간 내 통과, 만료 후 종료 6, 만료 경계 시각 처리
  V7  피로 지표 정확성 — 승인율·심야 비율·연속 승인·빠른 승인·버스트 계산값 대조
  V8  잘못된 입력 거부 — 빈 제목·음수 비용·결정자 없음·재결정·결정시각 역행, DB 무변경
  V9  DB/설정 변조·손상 감지 — 깨진 JSON, 지문 변조, 상태-결정 어긋남, 잘못된 설정
  V10 정상 흐름 오탐 없음 + 연동 — 전체 생애주기, 거부 경로, 목록/JSON 출력,
      mission/agenda 읽기 전용 참조 검증(존재/부재), 실데이터 무오염

실행: python3 test_composite.py
종료 코드: 0 = 전부 통과, 1 = 하나라도 실패
"""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent
SCRIPT = BASE / "approval_guard.py"
REAL_DB = BASE / "data" / "approvals.json"
REAL_CONFIG = BASE / "data" / "config.json"
OPS_AGENDA = BASE.parent / "data" / "agenda.json"

results = []  # (변수, 하위검사 이름, 통과 여부, 상세)


def check(var, name, cond, detail=""):
    results.append((var, name, bool(cond), detail))
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {var} {name}" + (f" — {detail}" if detail and not cond else ""))
    return cond


def run(db, config, *argv):
    cmd = [sys.executable, str(SCRIPT), "--db", str(db), "--config", str(config), *argv]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def file_hash(path: Path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_db(db: Path):
    return json.loads(db.read_text(encoding="utf-8"))


def assess(db, config, title, action, at, extra=()):
    rc, out, err = run(db, config, "assess", "--title", title, "--action", action,
                       "--at", at, "--json", *extra)
    rec = None
    if out.strip():
        try:
            rec = json.loads(out)
        except json.JSONDecodeError:
            rec = None
    return rc, rec, out, err


def main() -> int:
    print("=" * 70)
    print("승인 피로 가드 강화 검수 — 복합 테스트 (변수 10종)")
    print("=" * 70)
    real_db_hash_before = file_hash(REAL_DB)
    real_config_hash_before = file_hash(REAL_CONFIG)
    agenda_hash_before = file_hash(OPS_AGENDA)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db = tmp / "approvals.json"
        config = tmp / "config.json"

        # ---------------------------------------------------------------
        print("\n[V1] 저위험 자동 후보 라우팅")
        rc, rec, out, err = assess(
            db, config, "브리핑 파일 저장", "write", "2026-12-16T10:00:00+09:00",
            ["--target", "workspace/briefing.md", "--reversible",
             "--cost-level", "none", "--sensitivity", "internal", "--scope", "single"])
        check("V1", "assess 성공 JSON 반환", rec is not None, err)
        if rec:
            check("V1", "버킷=자동 통과 후보", rec["risk"]["bucket"] == "auto_candidate", rec["risk"]["bucket"])
            check("V1", "종료 코드 0", rc == 0, f"rc={rc}")
            # write 12 + internal 5 = 17
            check("V1", "점수 17 정확", rec["risk"]["score"] == 17, f"score={rec['risk']['score']}")
            total = sum(b["points"] for b in rec["risk"]["breakdown"])
            check("V1", "근거 합산=원점수", total == rec["risk"]["raw_score"], f"{total} vs {rec['risk']['raw_score']}")
            check("V1", "지문 64자 hex", len(rec["fingerprint"]) == 64 and all(c in "0123456789abcdef" for c in rec["fingerprint"]))
            check("V1", "초기 상태 pending", rec["status"] == "pending")
            v1_id = rec["id"]
            v1_fp = rec["fingerprint"]
        else:
            v1_id, v1_fp = 1, ""

        # 읽기 전용 작업은 0점에 가까움
        rc, rec_read, _, _ = assess(db, config, "메일 목록 조회", "read", "2026-12-16T10:01:00+09:00",
                                    ["--target", "Gmail", "--sensitivity", "public"])
        check("V1", "read+public 점수 0·자동 후보",
              rec_read is not None and rec_read["risk"]["score"] == 0 and rc == 0,
              f"rc={rc} rec={rec_read and rec_read['risk']}")

        # ---------------------------------------------------------------
        print("\n[V2] 고위험 차단 권고 라우팅")
        rc, rec2, _, err = assess(
            db, config, "비밀 키 외부 전송 결제", "payment", "2026-12-16T10:02:00+09:00",
            ["--target", "외부 결제처", "--irreversible", "--cost-krw", "500000",
             "--external", "--sensitivity", "secret", "--scope", "all",
             "--detail", "API 키 포함 결제 요청"])
        check("V2", "assess 성공", rec2 is not None, err)
        if rec2:
            check("V2", "버킷=차단 권고", rec2["risk"]["bucket"] == "block_recommended", rec2["risk"]["bucket"])
            check("V2", "종료 코드 4", rc == 4, f"rc={rc}")
            check("V2", "점수 100 캡", rec2["risk"]["score"] == 100 and rec2["risk"]["raw_score"] > 100,
                  f"score={rec2['risk']['score']} raw={rec2['risk']['raw_score']}")
            check("V2", "하드 룰 기록됨", len(rec2["risk"]["hard_rules"]) >= 2, str(rec2["risk"]["hard_rules"]))
            v2_id = rec2["id"]
        else:
            v2_id = 2

        # 중간 위험 → 검토 필요 (종료 3): send 25 + external 18 + personal 18 = 61
        rc, rec_mid, _, _ = assess(db, config, "고객 안내 메일 발송", "send", "2026-12-16T10:03:00+09:00",
                                   ["--target", "고객 메일", "--external", "--sensitivity", "personal"])
        check("V2", "중간 위험=검토 필요·종료 3",
              rec_mid is not None and rec_mid["risk"]["bucket"] == "review" and rc == 3 and rec_mid["risk"]["score"] == 61,
              f"rc={rc} rec={rec_mid and rec_mid['risk']}")

        # 하드 룰: secret+external 이지만 점수는 낮게 → 자동 후보에서 검토로 상향
        # read 0 + secret 32 + external 18 = 50 → 원래도 검토. 낮은 조합: share 28 대신 read+secret+external=50.
        # 더 낮은 하드룰 케이스: delete+all+irreversible = 35+22+22=79 → 차단. 하드룰 상향 확인용으로
        # 임계값을 높여( auto 90 ) 점수 50이 자동 후보가 되는 상황에서 하드룰이 검토로 올리는지 본다 (V3에서 수행).

        # ---------------------------------------------------------------
        print("\n[V3] 임계값 설정 가능성·경계값")
        # 경계: score == auto_threshold → 검토 필요 (자동은 score < auto)
        # score 17인 요청에 auto=17 → 검토 필요여야 함
        rc, rec_b1, _, _ = assess(db, config, "경계 테스트 A", "write", "2026-12-16T10:04:00+09:00",
                                  ["--target", "a.md", "--sensitivity", "internal", "--auto-threshold", "17"])
        check("V3", "score==auto 임계값 → 검토 필요",
              rec_b1 is not None and rec_b1["risk"]["score"] == 17 and rec_b1["risk"]["bucket"] == "review" and rc == 3,
              f"rc={rc} rec={rec_b1 and rec_b1['risk']}")
        # score == block_threshold → 차단 권고 (auto<block 유지 위해 auto도 함께 낮춤)
        rc, rec_b2, _, _ = assess(db, config, "경계 테스트 B", "write", "2026-12-16T10:05:00+09:00",
                                  ["--target", "b.md", "--sensitivity", "internal",
                                   "--auto-threshold", "10", "--block-threshold", "17"])
        check("V3", "score==block 임계값 → 차단 권고",
              rec_b2 is not None and rec_b2["risk"]["bucket"] == "block_recommended" and rc == 4,
              f"rc={rc} rec={rec_b2 and rec_b2['risk']}")
        # 설정 파일로 임계값 변경 후 반영
        rc, out, err = run(db, config, "config", "set", "--auto-threshold", "90", "--block-threshold", "95")
        check("V3", "config set 성공", rc == 0, err)
        rc, rec_b3, _, _ = assess(db, config, "하드룰 상향 테스트", "read", "2026-12-16T10:06:00+09:00",
                                  ["--target", "외부", "--external", "--sensitivity", "secret"])
        # 점수 50 < auto 90 이지만 secret+external 하드룰 → 검토 필요
        check("V3", "설정 반영+하드 룰이 자동 후보를 검토로 상향",
              rec_b3 is not None and rec_b3["risk"]["score"] == 50 and rec_b3["risk"]["bucket"] == "review",
              f"rec={rec_b3 and rec_b3['risk']}")
        # 잘못된 임계값 (auto >= block) 거부, 설정 무변경
        cfg_before = config.read_text(encoding="utf-8")
        rc, out, err = run(db, config, "config", "set", "--auto-threshold", "95")
        check("V3", "auto>=block 설정 거부(종료 1)", rc == 1, f"rc={rc}")
        check("V3", "거부 시 설정 파일 무변경", config.read_text(encoding="utf-8") == cfg_before)
        # 범위 밖 임계값 거부
        rc, _, _ = run(db, config, "config", "set", "--auto-threshold", "150")
        check("V3", "임계값 150 거부", rc == 1, f"rc={rc}")
        # 원래 임계값 복원
        rc, _, _ = run(db, config, "config", "set", "--auto-threshold", "30", "--block-threshold", "70")
        check("V3", "임계값 복원 성공", rc == 0, f"rc={rc}")

        # ---------------------------------------------------------------
        print("\n[V4] 지문 결정성")
        payload_a = {"title": "파일 저장", "action": "write", "target": "a.md", "detail": "내용",
                     "reversible": "yes", "cost_level": "none", "cost_krw": 0, "external": False,
                     "sensitivity": "internal", "scope": "single", "requester": "루카"}
        # 키 순서 다름 + 문자열 공백 다름
        payload_b = {"requester": " 루카 ", "scope": "single", "sensitivity": "internal", "external": False,
                     "cost_krw": 0, "cost_level": "none", "reversible": "yes", "detail": " 내용 ",
                     "target": "a.md", "action": "write", "title": " 파일 저장 "}
        payload_c = dict(payload_a, target="b.md")  # 내용 변경
        fa, fb, fc = tmp / "pa.json", tmp / "pb.json", tmp / "pc.json"
        fa.write_text(json.dumps(payload_a, ensure_ascii=False), encoding="utf-8")
        fb.write_text(json.dumps(payload_b, ensure_ascii=False, indent=4), encoding="utf-8")
        fc.write_text(json.dumps(payload_c, ensure_ascii=False), encoding="utf-8")
        rc1, fp_a, _ = run(db, config, "fingerprint", str(fa))
        rc2, fp_b, _ = run(db, config, "fingerprint", str(fb))
        rc3, fp_c, _ = run(db, config, "fingerprint", str(fc))
        check("V4", "키 순서·공백 무관 동일 지문", rc1 == 0 and fp_a.strip() == fp_b.strip(),
              f"{fp_a.strip()[:16]} vs {fp_b.strip()[:16]}")
        check("V4", "내용 변경 시 지문 변경", fp_a.strip() != fp_c.strip())
        # assess 지문과 fingerprint 명령 지문 일치 (같은 내용)
        rc, rec_same, _, _ = assess(db, config, "파일 저장", "write", "2026-12-16T10:07:00+09:00",
                                    ["--target", "a.md", "--detail", "내용", "--requester", "루카",
                                     "--sensitivity", "internal"])
        check("V4", "assess 지문 == fingerprint 명령 지문",
              rec_same is not None and rec_same["fingerprint"] == fp_a.strip(),
              f"{rec_same and rec_same['fingerprint'][:16]} vs {fp_a.strip()[:16]}")
        # 유니코드 상세 변경 감지
        payload_d = dict(payload_a, detail="내용★")
        fd = tmp / "pd.json"
        fd.write_text(json.dumps(payload_d, ensure_ascii=False), encoding="utf-8")
        _, fp_d, _ = run(db, config, "fingerprint", str(fd))
        check("V4", "유니코드 한 글자 차이도 지문 변경", fp_d.strip() != fp_a.strip())

        # ---------------------------------------------------------------
        print("\n[V5] 지문 이탈 감지")
        # V1 요청 승인 (10:00 생성, 10:05 승인, ttl 60분 → 11:05 만료)
        rc, out, err = run(db, config, "decide", str(v1_id), "--decision", "approve",
                           "--by", "루안", "--at", "2026-12-16T10:05:00+09:00", "--ttl-minutes", "60")
        check("V5", "승인 기록 성공", rc == 0, err)
        # 원본 페이로드로 검증 → 통과
        exec_ok = {"title": "브리핑 파일 저장", "action": "write", "target": "workspace/briefing.md",
                   "detail": "", "reversible": "yes", "cost_level": "none", "cost_krw": 0,
                   "external": False, "sensitivity": "internal", "scope": "single", "requester": ""}
        fe_ok = tmp / "exec-ok.json"
        fe_ok.write_text(json.dumps(exec_ok, ensure_ascii=False), encoding="utf-8")
        rc, out, err = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_ok),
                           "--at", "2026-12-16T10:30:00+09:00")
        check("V5", "원본 페이로드 검증 통과(종료 0)", rc == 0, f"rc={rc} {out} {err}")
        # 변조 페이로드 (대상 파일 변경) → drift 종료 5
        exec_bad = dict(exec_ok, target="workspace/other.md")
        fe_bad = tmp / "exec-bad.json"
        fe_bad.write_text(json.dumps(exec_bad, ensure_ascii=False), encoding="utf-8")
        rc, out, err = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_bad),
                           "--at", "2026-12-16T10:30:00+09:00")
        check("V5", "변조 페이로드 이탈 감지(종료 5)", rc == 5 and "이탈" in out, f"rc={rc} {out}")
        # 금액만 살짝 바꾼 변조도 감지
        exec_bad2 = dict(exec_ok, cost_krw=1000, cost_level="low")
        fe_bad2 = tmp / "exec-bad2.json"
        fe_bad2.write_text(json.dumps(exec_bad2, ensure_ascii=False), encoding="utf-8")
        rc, _, _ = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_bad2),
                       "--at", "2026-12-16T10:30:00+09:00")
        check("V5", "금액 변조도 이탈 감지(종료 5)", rc == 5, f"rc={rc}")
        # 미승인 요청 검증 → 종료 1
        rc, _, _ = run(db, config, "verify", str(v2_id), "--at", "2026-12-16T10:30:00+09:00")
        check("V5", "미승인 요청 검증 실패(종료 1)", rc == 1, f"rc={rc}")

        # ---------------------------------------------------------------
        print("\n[V6] 지문 만료 처리")
        # 만료 직전 (11:04) 통과
        rc, _, _ = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_ok),
                       "--at", "2026-12-16T11:04:00+09:00")
        check("V6", "만료 직전 검증 통과", rc == 0, f"rc={rc}")
        # 만료 경계: 만료 시각과 정확히 같으면 아직 유효 (at > expires 일 때만 만료)
        rc, _, _ = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_ok),
                       "--at", "2026-12-16T11:05:00+09:00")
        check("V6", "만료 시각과 동일하면 유효", rc == 0, f"rc={rc}")
        # 만료 후 (11:06) → 종료 6
        rc, out, _ = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_ok),
                         "--at", "2026-12-16T11:06:00+09:00")
        check("V6", "만료 후 검증 실패(종료 6)", rc == 6 and "만료" in out, f"rc={rc} {out}")
        # 만료 + 이탈 동시: 이탈이 먼저 보고됨 (종료 5)
        rc, _, _ = run(db, config, "verify", str(v1_id), "--exec-json", str(fe_bad),
                       "--at", "2026-12-16T12:00:00+09:00")
        check("V6", "이탈+만료 동시에는 이탈 우선(종료 5)", rc == 5, f"rc={rc}")
        # ttl 0 이하 거부
        rc, rec_ttl, _, _ = assess(db, config, "ttl 테스트", "read", "2026-12-16T10:10:00+09:00",
                                   ["--target", "x", "--sensitivity", "public"])
        rc2, _, _ = run(db, config, "decide", str(rec_ttl["id"]), "--decision", "approve",
                        "--by", "루안", "--ttl-minutes", "0", "--at", "2026-12-16T10:11:00+09:00")
        check("V6", "ttl 0 승인 거부(종료 1)", rc2 == 1, f"rc={rc2}")

        # ---------------------------------------------------------------
        print("\n[V7] 피로 지표 정확성")
        fdb = tmp / "fatigue-db.json"
        # 시나리오: 승인 6건(심야 2건, 빠른 승인 3건, 연속 4) + 거부 1건 + 승인 2건
        # 결정 순서: A A A A R A A  → 최장 연속 승인 4, 승인율 6/7
        # 심야(23~6): 승인 중 2건이 01:00, 02:00
        # 빠른 승인(<=30초): 승인 중 3건이 생성 후 10초 내 결정
        scenario = [
            # (생성, 결정, 결정시각) — 제목은 인덱스로 구분
            ("2026-12-16T14:00:00+09:00", "approve", "2026-12-16T14:00:10+09:00"),  # 빠름
            ("2026-12-16T14:01:00+09:00", "approve", "2026-12-16T14:01:10+09:00"),  # 빠름
            ("2026-12-16T14:02:00+09:00", "approve", "2026-12-16T14:05:00+09:00"),
            ("2026-12-16T14:06:00+09:00", "approve", "2026-12-16T14:06:05+09:00"),  # 빠름
            ("2026-12-16T15:00:00+09:00", "reject",  "2026-12-16T15:02:00+09:00"),
            ("2026-12-17T01:00:00+09:00", "approve", "2026-12-17T01:10:00+09:00"),  # 심야
            ("2026-12-17T02:00:00+09:00", "approve", "2026-12-17T02:10:00+09:00"),  # 심야
        ]
        for i, (created, decision, decided_at) in enumerate(scenario):
            rc, rec_i, _, err = assess(fdb, config, f"피로 시나리오 {i+1}", "write", created,
                                       ["--target", f"f{i}.md", "--sensitivity", "internal"])
            assert rec_i is not None, err
            rc, _, err = run(fdb, config, "decide", str(rec_i["id"]), "--decision", decision,
                             "--by", "루안", "--at", decided_at)
            assert rc == 0, err
        rc, out, err = run(fdb, config, "fatigue", "--json")
        stats = json.loads(out) if rc == 0 else {}
        check("V7", "fatigue JSON 성공", rc == 0 and bool(stats), err)
        check("V7", "승인율 6/7", stats.get("approved") == 6 and stats.get("rejected") == 1
              and abs(stats.get("approval_rate", 0) - 6 / 7) < 0.001, str(stats.get("approval_rate")))
        check("V7", "심야 승인 2건·비율 2/6", stats.get("night_approved") == 2
              and abs(stats.get("night_ratio", 0) - 2 / 6) < 0.001, str(stats.get("night_ratio")))
        check("V7", "최장 연속 승인 4", stats.get("longest_approval_streak") == 4,
              str(stats.get("longest_approval_streak")))
        check("V7", "빠른 승인 3건·비율 0.5", stats.get("rapid_approved") == 3
              and abs(stats.get("rapid_ratio", 0) - 0.5) < 0.001, str(stats.get("rapid_ratio")))
        check("V7", "피로 신호 존재", len(stats.get("signals", [])) >= 2, str(stats.get("signals")))
        # 리포트 파일 생성 + 핵심 수치 포함
        report_path = tmp / "fatigue.md"
        rc, out, _ = run(fdb, config, "fatigue", "--out", str(report_path))
        md = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
        check("V7", "리포트 파일 생성·승인율 포함", rc == 0 and "85.7%" in md and "전처리 계층" in md)
        # 빈 DB 피로 리포트도 오류 없이 0 지표
        empty_db = tmp / "empty.json"
        rc, out, _ = run(empty_db, config, "fatigue", "--json")
        empty_stats = json.loads(out) if rc == 0 else {}
        check("V7", "빈 이력 피로 지표 0·오류 없음", rc == 0 and empty_stats.get("fatigue_score") == 0
              and empty_stats.get("decided") == 0, str(empty_stats))

        # ---------------------------------------------------------------
        print("\n[V8] 잘못된 입력 거부·DB 무변경")
        db_before = read_db(db)
        n_before = len(db_before["requests"])
        rc, _, err = run(db, config, "assess", "--title", "   ", "--action", "write")
        check("V8", "빈 제목 거부(종료 1)", rc == 1, f"rc={rc}")
        rc, _, _ = run(db, config, "assess", "--title", "음수 비용", "--action", "payment", "--cost-krw", "-100")
        check("V8", "음수 비용 거부(종료 1)", rc == 1, f"rc={rc}")
        rc, _, _ = run(db, config, "assess", "--title", "시각 오류", "--action", "read", "--at", "어제")
        check("V8", "잘못된 --at 거부(종료 1)", rc == 1, f"rc={rc}")
        rc, _, _ = run(db, config, "assess", "--title", "유형 오류", "--action", "hack")
        check("V8", "허용되지 않은 action 거부(종료 2)", rc == 2, f"rc={rc}")
        # 결정자 없는 decide 거부
        rc, rec_p, _, _ = assess(db, config, "결정자 테스트", "read", "2026-12-16T16:00:00+09:00",
                                 ["--target", "x", "--sensitivity", "public"])
        pid = rec_p["id"]
        rc, _, _ = run(db, config, "decide", str(pid), "--decision", "approve", "--at", "2026-12-16T16:01:00+09:00")
        check("V8", "결정자 없는 승인 거부(종료 1)", rc == 1, f"rc={rc}")
        # 결정 시각 역행 거부
        rc, _, _ = run(db, config, "decide", str(pid), "--decision", "approve", "--by", "루안",
                       "--at", "2026-12-16T15:00:00+09:00")
        check("V8", "생성보다 이른 결정 시각 거부(종료 1)", rc == 1, f"rc={rc}")
        # 정상 결정 후 재결정 거부
        rc, _, _ = run(db, config, "decide", str(pid), "--decision", "reject", "--by", "루안",
                       "--at", "2026-12-16T16:02:00+09:00")
        check("V8", "정상 거부 기록 성공", rc == 0, f"rc={rc}")
        rc, _, _ = run(db, config, "decide", str(pid), "--decision", "approve", "--by", "루안",
                       "--at", "2026-12-16T16:03:00+09:00")
        check("V8", "재결정 거부(종료 1)", rc == 1, f"rc={rc}")
        # 거부된 요청 verify → 종료 1
        rc, _, _ = run(db, config, "verify", str(pid), "--at", "2026-12-16T16:04:00+09:00")
        check("V8", "거부 요청 검증 실패(종료 1)", rc == 1, f"rc={rc}")
        # 없는 ID
        rc, _, _ = run(db, config, "show", "9999")
        check("V8", "없는 ID show 거부(종료 1)", rc == 1, f"rc={rc}")
        rc, _, _ = run(db, config, "decide", "9999", "--decision", "approve", "--by", "루안")
        check("V8", "없는 ID decide 거부(종료 1)", rc == 1, f"rc={rc}")
        # 거부된 assess들이 DB를 오염시키지 않았는지: 정상 assess 2건(rec_ttl, rec_p)만 늘어야 함
        db_after = read_db(db)
        check("V8", "거부 입력이 DB에 기록되지 않음", len(db_after["requests"]) == n_before + 1,
              f"{n_before} → {len(db_after['requests'])} (정상 1건만 증가 기대)")

        # ---------------------------------------------------------------
        print("\n[V9] DB/설정 변조·손상 감지")
        # 깨진 JSON
        broken = tmp / "broken.json"
        broken.write_text("{이건 JSON이 아님", encoding="utf-8")
        rc, _, err = run(broken, config, "list")
        check("V9", "깨진 JSON 거부(종료 1, traceback 없음)", rc == 1 and "Traceback" not in err, err[:200])
        # 지문 변조: 제목만 바꾸고 지문 유지 → 로드 거부
        tampered = tmp / "tampered.json"
        data_t = read_db(db)
        data_t["requests"][0]["title"] = "조작된 제목"
        tampered.write_text(json.dumps(data_t, ensure_ascii=False), encoding="utf-8")
        rc, _, err = run(tampered, config, "list")
        check("V9", "지문 변조(제목 조작) 거부", rc == 1 and "지문" in err, err[:200])
        # 상태-결정 어긋남: approved인데 decision 없음
        tampered2 = tmp / "tampered2.json"
        data_t2 = read_db(db)
        target_req = next(r for r in data_t2["requests"] if r["status"] == "pending")
        target_req["status"] = "approved"
        tampered2.write_text(json.dumps(data_t2, ensure_ascii=False), encoding="utf-8")
        rc, _, err = run(tampered2, config, "list")
        check("V9", "결정 없는 approved 상태 거부", rc == 1, err[:200])
        # 승인 지문 조작
        tampered3 = tmp / "tampered3.json"
        data_t3 = read_db(db)
        approved_req = next(r for r in data_t3["requests"] if r["status"] == "approved")
        approved_req["decision"]["fingerprint"] = "0" * 64
        tampered3.write_text(json.dumps(data_t3, ensure_ascii=False), encoding="utf-8")
        rc, _, err = run(tampered3, config, "list")
        check("V9", "승인 지문 조작 거부", rc == 1 and "승인 지문" in err, err[:200])
        # ID 중복
        tampered4 = tmp / "tampered4.json"
        data_t4 = read_db(db)
        data_t4["requests"].append(dict(data_t4["requests"][0]))
        tampered4.write_text(json.dumps(data_t4, ensure_ascii=False), encoding="utf-8")
        rc, _, _ = run(tampered4, config, "list")
        check("V9", "ID 중복 거부", rc == 1, f"rc={rc}")
        # 잘못된 설정 파일 (auto >= block 직접 작성)
        bad_config = tmp / "bad-config.json"
        bad_config.write_text(json.dumps({"auto_threshold": 80, "block_threshold": 70}), encoding="utf-8")
        rc, _, err = run(db, bad_config, "assess", "--title", "x", "--action", "read")
        check("V9", "잘못된 설정 파일 거부(종료 1)", rc == 1, f"rc={rc} {err[:150]}")
        # 변조 시도는 원본 DB를 바꾸지 않음 (list는 읽기 전용)
        check("V9", "원본 DB 무변경", read_db(db)["next_id"] == db_after["next_id"])

        # ---------------------------------------------------------------
        print("\n[V10] 정상 흐름 오탐 없음 + 연동")
        life_db = tmp / "life.json"
        rc, rec_l, _, _ = assess(life_db, config, "회의록 Notion 기록", "write", "2026-12-16T09:00:00+09:00",
                                 ["--target", "Notion", "--detail", "루루 크루 회의 기록",
                                  "--sensitivity", "internal", "--requester", "루카"])
        check("V10", "생애주기 assess 정상", rec_l is not None and rc == 0, f"rc={rc}")
        lid = rec_l["id"]
        rc, out, _ = run(life_db, config, "list")
        check("V10", "list에 요청 표시", rc == 0 and "회의록 Notion 기록" in out)
        rc, out, _ = run(life_db, config, "list", "--json")
        parsed = json.loads(out) if rc == 0 else []
        check("V10", "list --json 파싱 가능", len(parsed) == 1 and parsed[0]["id"] == lid)
        rc, out, _ = run(life_db, config, "show", str(lid), "--json")
        shown = json.loads(out) if rc == 0 else {}
        check("V10", "show --json 지문 일치", shown.get("fingerprint") == rec_l["fingerprint"])
        rc, _, _ = run(life_db, config, "decide", str(lid), "--decision", "approve", "--by", "루안",
                       "--at", "2026-12-16T09:10:00+09:00", "--note", "정상 승인")
        check("V10", "decide approve 정상", rc == 0, f"rc={rc}")
        # 페이로드 미지정 verify (저장 내용 자체 점검) → 통과
        rc, out, _ = run(life_db, config, "verify", str(lid), "--at", "2026-12-16T09:20:00+09:00")
        check("V10", "verify 통과(종료 0)", rc == 0 and "검증 통과" in out, f"rc={rc} {out}")
        # --exec-fingerprint 직접 지정 경로
        rc, _, _ = run(life_db, config, "verify", str(lid), "--exec-fingerprint", rec_l["fingerprint"],
                       "--at", "2026-12-16T09:20:00+09:00")
        check("V10", "exec-fingerprint 직접 지정 통과", rc == 0, f"rc={rc}")
        # 버킷 필터
        rc, out, _ = run(life_db, config, "list", "--bucket", "block_recommended")
        check("V10", "버킷 필터 빈 결과 정상", rc == 0 and "없습니다" in out)
        # 연동: 존재하는 안건 ID 참조 (agenda.json 실데이터 읽기 전용)
        if OPS_AGENDA.exists():
            agenda_data = json.loads(OPS_AGENDA.read_text(encoding="utf-8"))
            real_agenda_id = agenda_data["items"][0]["id"] if agenda_data.get("items") else None
        else:
            real_agenda_id = None
        if real_agenda_id is not None:
            rc, rec_ref, _, err = assess(life_db, config, "안건 연동 테스트", "schedule",
                                         "2026-12-16T09:30:00+09:00",
                                         ["--target", "브리핑", "--agenda-id", str(real_agenda_id)])
            check("V10", "실존 안건 참조 연동 성공", rec_ref is not None and bool(rec_ref.get("agenda_ref")), err)
            rc, _, err = run(life_db, config, "assess", "--title", "없는 안건", "--action", "read",
                             "--agenda-id", "99999")
            check("V10", "없는 안건 참조 거부(종료 1)", rc == 1, f"rc={rc} {err[:150]}")
        else:
            check("V10", "실존 안건 참조 연동 (안건 데이터 없음 — 건너뜀)", True)
            check("V10", "없는 안건 참조 거부 (안건 데이터 없음 — 건너뜀)", True)
        # 비용 금액 → 비용 수준 자동 산정
        rc, rec_cost, _, _ = assess(life_db, config, "비용 산정 테스트", "payment", "2026-12-16T09:40:00+09:00",
                                    ["--target", "상점", "--cost-krw", "5000"])
        check("V10", "5,000원 → cost_level low 자동 산정",
              rec_cost is not None and rec_cost["cost_level"] == "low",
              f"{rec_cost and rec_cost['cost_level']}")
        rc, rec_cost2, _, _ = assess(life_db, config, "비용 산정 테스트2", "payment", "2026-12-16T09:41:00+09:00",
                                     ["--target", "상점", "--cost-krw", "250000"])
        check("V10", "250,000원 → cost_level high 자동 산정",
              rec_cost2 is not None and rec_cost2["cost_level"] == "high",
              f"{rec_cost2 and rec_cost2['cost_level']}")
        # 대상 미상 가산점
        rc, rec_unk, _, _ = assess(life_db, config, "대상 미상 테스트", "write", "2026-12-16T09:42:00+09:00",
                                   ["--sensitivity", "internal"])
        target_pts = next((b["points"] for b in rec_unk["risk"]["breakdown"] if b["factor"] == "target"), None) if rec_unk else None
        check("V10", "대상 미상 +8 가산", target_pts == 8, f"target_pts={target_pts}")

    # 실데이터 무오염 최종 검사
    print("\n[무오염] 실데이터 해시 검사")
    check("V10", "실데이터 approvals.json 무오염", file_hash(REAL_DB) == real_db_hash_before)
    check("V10", "실데이터 config.json 무오염", file_hash(REAL_CONFIG) == real_config_hash_before)
    check("V10", "agenda.json 무오염 (읽기 전용 연동)", file_hash(OPS_AGENDA) == agenda_hash_before)

    # ---------------------------------------------------------------
    print("\n" + "=" * 70)
    by_var = {}
    for var, name, ok, detail in results:
        by_var.setdefault(var, []).append(ok)
    all_pass = True
    for var in sorted(by_var.keys(), key=lambda v: int(v[1:])):
        oks = by_var[var]
        passed = all(oks)
        all_pass = all_pass and passed
        print(f"{var}: {'PASS' if passed else 'FAIL'} ({sum(oks)}/{len(oks)} 하위검사)")
    total = len(results)
    passed_total = sum(1 for _, _, ok, _ in results if ok)
    print(f"\n하위검사 {passed_total}/{total} 통과")
    if all_pass:
        print("최종 판정: PASS — 강화 검수 통과")
        return 0
    print("최종 판정: FAIL — 실패 변수를 강화한 뒤 전체 재검사 필요")
    for var, name, ok, detail in results:
        if not ok:
            print(f"  실패: {var} {name} — {detail}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
