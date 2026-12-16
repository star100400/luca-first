# 승인 피로 가드 (Approval Fatigue Guard)

승인 요청을 정리·분류해 판단 품질을 높이는 전처리 도구. 루루 크루 운영·지원부 특화 기능.
Python 3 표준 라이브러리만 사용하며 추가 패키지 설치는 필요 없다.

> **전처리 계층 선언 (중요)**
> 이 도구는 **Muse 자체 승인 시스템을 우회하지 않는 전처리 계층**이다.
> 실제 승인을 대신하지 않으며, 승인 권한을 부여하지도 않는다.
> "자동 통과 후보" 버킷도 실제 자동 승인이 아니라 "낮은 위험이라 가벼운 확인으로 충분하다"는
> 분류 표시일 뿐이다. 최종 승인/거부는 언제나 Muse의 실제 승인 카드와 사용자 본인이 한다.
> 이 도구의 `decide` 기록은 승인 시점 지문을 고정해 두는 전처리 기록이며,
> 실행 자체의 허용 여부는 Muse 승인 시스템이 결정한다.

## 파일 구성

```
approval-guard/
├── approval_guard.py      # 본체 CLI (위험점수·라우팅·지문·피로 리포트)
├── test_composite.py      # 강화 검수 복합 테스트 (변수 10종, 재검사 가능)
├── README.md
├── data/
│   ├── approvals.json     # 승인 요청·결정 이력 (assess 시 자동 생성)
│   └── config.json        # 임계값 등 설정 (config set 시 생성, 없으면 기본값)
├── reports/               # 피로 지표 리포트 기본 출력 위치
└── samples/               # 실행 페이로드 샘플 (exec-ok.json / exec-drifted.json)
```

데이터·설정 경로는 `--db <경로>` / `--config <경로>`로 바꿀 수 있다.

## 기능

### 1. 위험점수 엔진 (0~100)

요청 맥락 7개 요인을 합산하고 항목별 근거(breakdown)를 함께 출력한다.

| 요인 | 값 | 기본 가산점 |
|---|---|---|
| 작업 유형 `action` | read / schedule / write / send / share / exec / delete / payment / credential | 0 / 8 / 12 / 25 / 28 / 30 / 35 / 38 / 42 |
| 되돌리기 `reversible` | yes / partial / no | 0 / 8 / 22 |
| 비용 규모 `cost_level` | none / low / medium / high | 0 / 4 / 12 / 24 |
| 외부 전송 `external` | 없음 / 있음 | 0 / 18 |
| 데이터 민감도 `sensitivity` | public / internal / personal / secret | 0 / 5 / 18 / 32 |
| 영향 범위 `scope` | single / bulk / all | 0 / 12 / 22 |
| 대상 명시 | 명시 / 미상·빈 값 | 0 / 8 |

- 비용은 `--cost-krw` 금액에서 자동 산정된다 (0원 none, 1만 미만 low, 10만 미만 medium, 10만 이상 high). `--cost-level`을 직접 지정하면 그 값이 우선한다.
- 합산 점수는 100으로 캡되며 원점수(raw_score)도 함께 기록된다.
- 하드 룰: 점수와 무관하게 최소 "검토 필요"로 끌어올리는 조합 — ① secret 데이터의 외부 전송, ② 고액·비가역 결제, ③ 전체 범위 비가역 삭제.
- 가중치는 설정 파일 `weights`로 덮어쓸 수 있다 (`config show`에서 유효 가중치 확인).

### 2. 3버킷 라우팅 (임계값 설정 가능)

| 버킷 | 조건 (기본 임계값) | 의미 | `assess` 종료 코드 |
|---|---|---|---|
| 자동 통과 후보 `auto_candidate` | 점수 < 30 | 낮은 위험 — 가벼운 확인으로 충분하다는 분류 (실제 자동 승인 아님) | 0 |
| 검토 필요 `review` | 30 ≤ 점수 < 70 | 근거를 보고 판단할 것 | 3 |
| 차단 권고 `block_recommended` | 점수 ≥ 70 | 승인 전에 강한 근거가 필요 | 4 |

임계값은 `config set --auto-threshold --block-threshold`로 저장하거나, `assess`에 같은 옵션을 줘서 이번 평가만 덮어쓸 수 있다. `auto >= block`인 설정은 거부된다.

### 3. 승인 지문 (fingerprint)

- 요청 내용(제목·유형·대상·상세·되돌리기·비용·외부전송·민감도·범위·요청자)을 정규화(키 정렬, 문자열 공백 제거)한 뒤 SHA-256 해시로 기록한다. 키 순서나 공백만 다른 페이로드는 같은 지문이 된다.
- `decide --decision approve` 시 승인 시점 지문이 고정되고 유효기간(기본 60분, `--ttl-minutes`)이 기록된다.
- 실행 전에 `verify <id> --exec-json <실행 페이로드>`로 검증한다.
  - 지문 일치 + 유효기간 내 → 통과 (종료 0)
  - 지문 불일치 → 이탈(drift) 감지, 재승인 필요 (종료 5)
  - 유효기간 경과 → 만료(expired), 재승인 필요 (종료 6). 만료 시각과 정확히 같은 순간은 아직 유효하다.
  - 미승인/거부/없는 요청 → 종료 1
- `fingerprint <파일>` 명령으로 실행 페이로드 JSON의 지문을 미리 계산할 수 있다. `--exec-fingerprint`로 지문을 직접 지정해 검증할 수도 있다.
- 저장된 지문이 내용과 어긋나는 DB는 변조로 보고 로드 자체를 거부한다.

### 4. 피로 지표 리포트

승인 이력에서 고무도장화 신호를 계산해 마크다운 리포트(`reports/fatigue-YYYY-MM-DD.md`)와 JSON으로 출력한다.

- 승인율 (승인 / 결정 완료)
- 심야 승인 비율 — 기본 23시~6시 KST (설정 `night_start_hour`/`night_end_hour`로 변경 가능, 자정 넘는 구간 지원)
- 최장 연속 승인 구간과 구간 목록
- 빠른 승인 비율 — 요청 후 기본 30초 이내 승인 (고무도장 의심 신호), 결정 소요 중앙값
- 같은 분(minute) 최대 승인 몰림 (일괄 처리 패턴)
- 고위험 승인 비율 — 검토 필요/차단 권고 버킷 중 승인된 비율
- 피로 점수 0~100과 수준(낮음/주의/높음), 신호 해석과 권고 문장

## 사용법

```bash
cd ~/workspace/crew-tools/ops/approval-guard

# 1) 승인 요청 평가 (위험점수·버킷·지문 발급)
python3 approval_guard.py assess --title "브리핑 파일 저장" --action write \
  --target "workspace/reports/briefing.md" --detail "일일 브리핑 마크다운 저장" \
  --requester 루카 --reversible --cost-level none --sensitivity internal
# → 위험점수 17/100, 자동 통과 후보, 종료 코드 0

python3 approval_guard.py assess --title "비밀 키 포함 결제 실행" --action payment \
  --target "외부 결제처" --irreversible --cost-krw 500000 --external \
  --sensitivity secret --scope all
# → 위험점수 100/100, 차단 권고, 종료 코드 4

# 2) 목록·상세
python3 approval_guard.py list
python3 approval_guard.py list --bucket review --json
python3 approval_guard.py show 1

# 3) 결정 기록 (전처리 지문 고정 — 실제 승인은 Muse 승인 카드에서)
python3 approval_guard.py decide 1 --decision approve --by 루안 --ttl-minutes 60
python3 approval_guard.py decide 3 --decision reject --by 루안 --note "비밀 데이터 외부 전송 불가"

# 4) 실행 전 검증
python3 approval_guard.py verify 1 --exec-json samples/exec-ok.json       # 통과, 종료 0
python3 approval_guard.py verify 1 --exec-json samples/exec-drifted.json  # 이탈 감지, 종료 5
python3 approval_guard.py fingerprint samples/exec-ok.json                 # 지문만 계산

# 5) 피로 지표 리포트
python3 approval_guard.py fatigue              # reports/fatigue-YYYY-MM-DD.md 생성
python3 approval_guard.py fatigue --json       # JSON 통계
python3 approval_guard.py fatigue --stdout     # 화면 출력

# 6) 설정
python3 approval_guard.py config show
python3 approval_guard.py config set --auto-threshold 25 --block-threshold 65 --ttl-minutes 30
```

되돌리기 옵션은 `--reversible`(가능) / `--partial`(부분) / `--irreversible`(불가) 플래그 또는 `--reversibility yes|partial|no` 값 지정을 모두 지원한다. 테스트·재현용으로 `--at <ISO 시각>`을 주면 요청/결정/검증 시각을 고정할 수 있다.

## 기존 도구 연동 (읽기 전용)

- `--mission-id <id>`: `../data/missions.json`(mission_gate.py 데이터)에서 임무 존재를 확인해 참조를 기록한다.
- `--agenda-id <id>`: `../data/agenda.json`(agenda_tracker.py 데이터)에서 안건 존재를 확인해 참조를 기록한다.
- 존재하지 않는 ID를 참조하면 평가를 거부한다(종료 1). 연동 파일은 읽기만 하며 절대 수정하지 않는다 (복합 테스트의 무오염 해시 검사로 보장).
- 임무 게이트(`mission_gate.py status`)와 함께 쓰면 "검수 통과 + 위험 분류 + 지문 고정" 3중 전처리로 보고 품질을 높일 수 있다.

## 입력 검증·무결성

- 빈 제목, 음수 비용, 잘못된 `--at` 시각, 허용되지 않은 작업 유형은 거부한다.
- `decide`는 결정자(`--by`) 필수, 재결정 금지, 요청 생성보다 이른 결정 시각 금지, 유효기간 양수만 허용한다.
- DB 로드 시 구조·허용값·ID 중복·`next_id` 정합성·지문 재계산 일치·승인 지문 일치·상태-결정 정합성을 전부 검증한다. 변조/손상 시 traceback 없이 종료 1로 거부하고 파일을 바꾸지 않는다.
- 거부된 입력은 DB에 기록되지 않는다.

## 종료 코드

| 명령 | 코드 | 의미 |
|---|---|---|
| assess | 0 / 3 / 4 / 1 | 자동 통과 후보 / 검토 필요 / 차단 권고 / 오류 |
| verify | 0 / 5 / 6 / 1 | 지문 일치·유효 / 지문 이탈 / 만료 / 오류(미승인·거부 등) |
| 그 외 | 0 / 1 / 2 | 성공 / 실패 / 사용법 오류(argparse) |

스크립트 연동 예: `python3 approval_guard.py verify 1 --exec-json exec.json && echo 실행 전 검증 통과`

## 실제 실행 결과 (2026-12-16 검증)

샘플 승인 요청 3건으로 CLI를 실제로 실행해 확인한 결과다. 데이터는 `data/approvals.json`, 리포트는 `reports/fatigue-2026-12-16.md`에 남아 있다.

- 저위험 "브리핑 파일 저장" (write·되돌리기 가능·internal) → **17점, 자동 통과 후보, 종료 0**, 지문 `24ac1e92…`
- 중위험 "고객 안내 메일 발송" (send·외부전송·personal) → **61점, 검토 필요, 종료 3**
- 고위험 "비밀 키 포함 결제 실행" (payment·비가역·50만원·외부전송·secret·all) → **100점(원점수 156), 차단 권고, 종료 4**, 하드 룰 2건 기록
- 결정: 1·2번 승인(지문 고정, 60분 유효), 3번 거부 → 목록에 상태·버킷·지문 표시 확인
- 검증: 원본 페이로드(`samples/exec-ok.json`) → **검증 통과 종료 0** / 대상만 바꾼 페이로드(`samples/exec-drifted.json`) → **지문 이탈 감지 종료 5**
- 피로 리포트: 승인율 66.7%(2/3), 심야 승인 0.0%, 최장 연속 승인 2건, 피로 점수 25/100(낮음) — 빠른 승인 신호는 데모 실행 특성상 포함됨

## 강화 검수 결과 (2026-12-16)

테스트 변수 10가지를 하나의 복합 문제로 만들어 `test_composite.py`(하위검사 79개)로 한 번에 전부 검증했다. 재검사는 `python3 test_composite.py` 한 번으로 가능하며, 실데이터는 건드리지 않는다(임시 분리 DB/설정 사용, 종료 시 실데이터 무오염 해시 검사 포함).

- **1차 검사: FAIL** — V1·V3·V5·V6 실패 (하위검사 67/73). 발견된 구멍: `--reversible` 플래그 사용 시 인자 오류로 평가가 거부되는 사용성 문제(→ `--reversible` 플래그와 `--reversibility` 값 지정을 모두 지원하도록 강화), 차단 경계 테스트의 임계값 조합 오류(테스트 보정), V5·V6은 V1 실패의 연쇄.
- **2차 검사: PASS** — 변수 10/10, 하위검사 79/79, 실데이터 무오염. 최종 판정 `PASS — 강화 검수 통과`, 종료 코드 0.
- 이후 비용 금액 표시 형식(500,000.0원 → 500,000원)을 다듬고 **3차 재검사**로 전체 통과를 다시 확인했다.

변수 목록: V1 저위험 자동 후보 라우팅(점수·근거 합산), V2 고위험 차단 권고·하드 룰, V3 임계값 설정·경계값 판정, V4 지문 결정성(키 순서·공백 무관, 내용 변경 감지), V5 지문 이탈 감지, V6 지문 만료 처리·경계 시각, V7 피로 지표 정확성(승인율·심야·연속·빠른 승인), V8 잘못된 입력 거부·DB 무변경, V9 DB/설정 변조·손상 감지, V10 정상 흐름 오탐 없음·기존 도구 연동·실데이터 무오염.

## 운영 메모

- 승인 카드가 뜨기 전에 `assess`로 위험 근거를 먼저 정리하면, 카드에서 볼 핵심(버킷·근거·지문)이 한눈에 들어온다.
- 승인이 길어질 작업은 `decide`로 지문을 고정하고, 실행 직전 `verify`로 이탈·만료를 확인하는 습관을 권고한다.
- 주 1회 `fatigue` 리포트로 심야·연속 승인 패턴을 점검하면 고무도장화를 조기에 발견할 수 있다.
