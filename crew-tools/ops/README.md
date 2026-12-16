# 루루 크루 운영·지원부 도구 (ops)

운영·지원부(부서장 소라)가 만든 CLI 도구 2종. 루카와 서브에이전트가 실제 업무에서 직접 실행해 쓴다.
Python 3 표준 라이브러리만 사용하며 추가 패키지 설치는 필요 없다. (환경 확인: Python 3.12.3, Pillow/numpy/scipy/requests 설치돼 있으나 본 도구는 사용하지 않음)

## 파일 구성

```
ops/
├── agenda_tracker.py      # 안건 관리 + 일일 브리핑
├── mission_gate.py        # 임무 검수 게이트
├── test_composite.py      # 강화 검수 복합 테스트 (프로그램별 변수 10개, 재검사 가능)
├── README.md
├── data/
│   ├── agenda.json        # 안건 데이터 (init으로 초기 3건 등록됨)
│   └── missions.json      # 임무 게이트 데이터 (create 시 자동 생성)
├── reports/               # 브리핑·게이트 리포트 기본 출력 위치
└── tests/                 # 테스트용 데이터와 산출물 (test-*.json, gate-report-*.md 등)
```

데이터 파일 경로는 두 도구 모두 `--db <경로>`로 바꿀 수 있다. 기본값은 스크립트 위치 기준 `data/` 아래다.

---

## 1. agenda_tracker.py — 안건 관리·일일 브리핑

남은 안건을 JSON으로 관리하고(add/list/update/done), 매일 브리핑 마크다운을 생성한다.

### 사용법

```bash
cd ~/workspace/crew-tools/ops

# 초기 안건 3건 등록 (Shop Pay 연결 마무리 / 여행 커넥터 재시도 / 매일 Gmail 요약 결정)
python3 agenda_tracker.py init

# 안건 목록 (기본: 완료 제외, 우선순위순)
python3 agenda_tracker.py list
python3 agenda_tracker.py list --all            # 완료 포함
python3 agenda_tracker.py list --status blocked # 상태 필터: pending|in_progress|blocked|done

# 새 안건 등록
python3 agenda_tracker.py add "제목" --description "설명" --priority high --owner 루카 --due 2026-12-20 --tags 태그1,태그2

# 안건 수정 (상태·우선순위·담당·기한·메모)
python3 agenda_tracker.py update 2 --status in_progress --note "커넥터 상태 재확인 중"

# 완료 처리
python3 agenda_tracker.py done 1 --note "연결 완료"

# 일일 브리핑 생성 (기본: reports/briefing-YYYY-MM-DD.md, 날짜는 KST 오늘)
python3 agenda_tracker.py briefing
python3 agenda_tracker.py briefing --date 2026-12-17 --out reports/custom.md
python3 agenda_tracker.py briefing --stdout     # 화면 출력만
```

### 입력/출력 형식

- 데이터: `data/agenda.json` — `{"next_id": N, "items": [...]}`. 각 안건은 `id, title, description, status(pending|in_progress|blocked|done), priority(high|normal|low), owner, due, tags[], notes[{at,text}], created_at, updated_at, done_at` 필드를 가진다. 시각은 KST ISO 형식(`2026-12-16T16:49:22+09:00`).
- 브리핑 출력: 마크다운. 요약(전체/남은/우선순위 높음/완료 건수), 오늘 집중할 안건(우선순위 높음), 진행 중, 대기 중, 막힌 안건, 완료된 안건 섹션으로 구성된다.

### 입력 검증 (강화 검수에서 추가)

- 제목이 비었거나 공백뿐인 `add`/`update --title`은 거부한다(종료 1). 제목 앞뒤 공백은 제거해 저장한다.
- 미완료 안건과 제목이 중복되는 등록·수정은 거부한다(종료 1). 완료된 안건과 같은 제목은 재등록할 수 있다.
- `--due`와 `briefing --date`는 `YYYY-MM-DD` 형식의 실존 날짜만 허용한다(`2026-02-30` 등 거부, 종료 1). `update --due ""`로 기한을 지울 수 있다.
- 데이터 파일은 읽을 때 구조·값을 검증한다: 필수 필드, `status`/`priority` 허용값, 안건 ID 중복, `next_id` 정합성, `due` 실존 날짜 등. 손상 시 traceback 없이 오류 메시지와 종료 1로 거부하고 파일을 바꾸지 않는다.
- `done` 후 `update --status pending` 등으로 되돌리면 `done_at`이 초기화된다.

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 성공 |
| 1 | 실패 (없는 안건 ID, 변경 내용 없음, 빈 제목·중복 제목·잘못된 날짜, JSON 오류·손상 등) |
| 2 | 사용법 오류 (argparse) |

---

## 2. mission_gate.py — 임무 검수 게이트

임무 유형별 필수 검수 체크리스트를 생성하고 항목별 통과를 기록한다. **전 항목을 통과해야만 "보고 가능"** 상태가 되며, 통과/실패는 종료 코드와 리포트 파일로 명확히 알린다. 운영 규칙 5(검수)·6(최종 보고)의 게이트 역할을 한다.

### 임무 유형과 필수 항목

| 유형 | 부서 | 필수 항목 수 | 핵심 항목 |
|---|---|---|---|
| `image` | 디자인·영상부 | 6 | 전장 직접 열어 검수, 인원·캐릭터 동일성, 컷아웃·합성 경계, 해상도·형식, 명명 규칙, 루카 최종 검수 |
| `code` | 코드 작성부 | 6 | 설계 검토, 실제 실행 테스트, 출력 검증, 에러 처리·종료 코드, README, 루카 최종 검수 |
| `records` | 기록·문서부 | 5 | 원자료 대조, 이름·날짜 정확성, Notion 기록, 오탈자·양식, 루카 최종 검수 |
| `info` | 정보탐색부 | 5 | 출처 교차 확인, 최신성, 정밀 검사, 보고서 양식, 루카 검열 |
| `music` | 음악·콘텐츠부 | 4 | 가사·프롬프트 기록, 재생 확인, 메타데이터, 루카 최종 검수 |
| `ops` | 운영·지원부 | 5 | 안건·일정 확인, 담당자 배정, 브리핑 생성, 후속 조치 등록, 루카 최종 검수 |

### 사용법

```bash
cd ~/workspace/crew-tools/ops

# 유형별 체크리스트 템플릿 조회
python3 mission_gate.py templates

# 임무 생성 (체크리스트 자동 생성, 초기 상태: 보고 불가)
python3 mission_gate.py create --type image --title "전 인원 단체샷 검수" --owner 비비 --description "62명 단체샷 최종 검수"

# 임무 목록·상세
python3 mission_gate.py list
python3 mission_gate.py show 1

# 항목 통과 기록 (검수자·메모·시각 자동 기록)
python3 mission_gate.py check 1 img_open --by 루카 --note "전장 직접 열어 확인"
python3 mission_gate.py check 1 --all --by 루카   # 전 항목 일괄 통과

# 통과 취소
python3 mission_gate.py uncheck 1 img_luca

# 게이트 판정만 확인 (스크립트 연동용)
python3 mission_gate.py status 1

# 검수 리포트 마크다운 생성 (기본: reports/gate-report-<id>.md)
python3 mission_gate.py report 1
python3 mission_gate.py report 1 --stdout
```

### 입력/출력 형식

- 데이터: `data/missions.json` — `{"next_id": N, "missions": [...]}`. 각 임무는 `id, type, title, owner, description, checklist[{item_id, name, criteria, passed, checked_by, checked_at, note}], created_at, updated_at`를 가진다.
- 리포트 출력: 마크다운 표(항목·검수 기준·결과·검수자·검수 시각·메모)와 판정 섹션. 미통과 시 남은 항목과 기준을 나열한다.

### 종료 코드 (게이트 판정)

| 코드 | 의미 |
|---|---|
| 0 | 성공 / 게이트 통과 — **보고 가능** (`status`, `show`, `report`, `check`, `uncheck` 기준) |
| 1 | 실패 / 게이트 미통과 — **보고 불가** (미통과 항목 존재, 없는 임무·항목 등) |
| 2 | 사용법 오류 (argparse) |

`check`로 항목을 기록해도 게이트가 아직 안 열렸으면 종료 코드 1을 반환한다. 다른 스크립트에서 `python3 mission_gate.py status 1 && echo 보고 가능`처럼 연동할 수 있다.

### 입력·게이트 검증 (강화 검수에서 추가)

- `create --title`이 비었거나 공백뿐이면 거부한다(종료 1).
- `check`는 검수자 `--by`가 필수다. 검수자 없는 통과 기록은 거부한다(종료 1). 항목 id와 `--all`을 동시에 지정해도 거부한다.
- 데이터 파일은 읽을 때 게이트 무결성을 검증한다: 각 임무의 체크리스트가 유형별 필수 항목과 정확히 일치하는지(항목 삭제로 게이트를 여는 우회 차단), 통과 항목에 검수자·검수 시각이 기록됐는지(통과 위조 차단), 임무 ID 중복·`next_id` 정합성, `passed` 불리언 여부 등. 손상 시 traceback 없이 종료 1로 거부한다. 빈 체크리스트는 어떤 경우에도 "보고 가능"이 되지 않는다.

---

## 테스트 결과 (2026-12-16 실행 검증)

실제 실행해 확인한 결과다. 상세 산출물은 `tests/`와 `reports/`에 있다.

### agenda_tracker.py

- `init` → 초기 3건 등록, 종료 코드 0. 출력: `[1] [대기] [높음] Shop Pay 연결 마무리`, `[2] 여행 커넥터(Expedia·MyRealTrip·Klook) 재시도`, `[3] 매일 Gmail 요약 설정 여부 결정`
- `list` → 3건 표시(설명 포함), 종료 코드 0
- `briefing` → `reports/briefing-2026-12-16.md` 생성 (남은 안건 3건/전체 3건), 종료 코드 0
- 테스트 DB에서 `add`/`update --status in_progress --note`/`done`/`list --all`/`briefing` 전부 정상. 없는 ID(999) 업데이트는 오류 메시지와 함께 종료 코드 1.

### mission_gate.py

- `create --type image` → 필수 6항목 체크리스트 생성, 상태 "보고 불가", 종료 코드 0
- 일부 통과(2/6: `img_open`, `img_identity`) → `status`·`report` 모두 **보고 불가, 종료 코드 1**. 리포트(`tests/gate-report-partial.md`)에 미통과 4항목과 기준 명시
- 전부 통과(6/6) → `status`·`show`·`report` 모두 **보고 가능, 종료 코드 0**. 리포트(`tests/gate-report-passed.md`) 판정: "전 항목 통과. 루안에게 최종 보고할 수 있다."
- `uncheck img_luca` → 다시 보고 불가(5/6, 종료 코드 1)로 복귀 확인 후 재통과 복원
- `ops` 유형 임무 + `check --all` → 5/5 통과, 보고 가능, 종료 코드 0
- 오류 경로: 없는 임무 ID·없는 항목 id 모두 오류 메시지와 종료 코드 1

## 강화 검수 결과 (2026-12-16, 비전검사기 방식 소급 적용)

프로그램별로 테스트 변수 10가지를 정해 하나의 복합 테스트(`test_composite.py`, 하위검사 130개)로 한 번에 검사했다. 정상 케이스를 섞어 오탐도 함께 확인했다. 재검사는 `python3 test_composite.py` 한 번으로 가능하며, 실데이터(`data/`)는 건드리지 않는다(임시 분리 DB 사용, 종료 시 실데이터 무오염 해시 검사 포함).

- **1차 검사: FAIL** — agenda 4/10, gate 7/10 (하위검사 95/130). 발견된 구멍: 빈 제목 등록 허용, 중복 제목 허용, 잘못된 기한 날짜 허용, 구조 손상 JSON에서 traceback/오동작, 브리핑 날짜 미검증, done 복귀 시 `done_at` 잔류, 빈 임무 제목 허용, 검수자 없는 통과 기록 허용, 빈 체크리스트·필수 항목 삭제·검수자 없는 통과 위조로 게이트 우회 가능.
- **강화**: 위 "입력 검증"/"입력·게이트 검증" 항목의 검증을 두 프로그램에 추가했다. 기존 사용법·종료 코드 규약은 유지했고, 기존 실데이터와 `tests/` 데이터가 새 검증에서도 정상 로드됨을 확인했다.
- **2차 검사: PASS** — agenda 10/10, gate 10/10, 하위검사 130/130, 실데이터 무오염. 최종 판정 `PASS — 강화 검수 통과`, 종료 코드 0.

변수 목록 — agenda: A1 없는 ID 거부, A2 빈 제목 거부, A3 중복 등록 거부, A4 잘못된 상태·우선순위·기한 거부, A5 done 후 목록 제외/필터, A6 변경 없는 update 거부·정상 반영, A7 깨진 JSON 거부, A8 구조 손상 JSON 거부, A9 브리핑 정확성, A10 정상 흐름 오탐 없음. gate: M1 미통과 시 보고 불가, M2 전부 통과 시 보고 가능, M3 없는 임무 ID 거부, M4 없는 항목 거부, M5 uncheck 복귀, M6 유형별 항목 수, M7 잘못된 유형·빈 제목 거부, M8 check 규칙(검수자 필수 등), M9 손상 JSON·게이트 우회 차단, M10 리포트·목록 정확성.

## 운영 메모

- 임무를 시작할 때 `mission_gate.py create`로 게이트를 열고, 부서장 보고 전에 `report`를 생성해 루카 검수 자료로 붙인다.
- 매일 아침 `agenda_tracker.py briefing`으로 브리핑을 만들고, 남은 안건은 `update`/`done`으로 갱신한다.
- 테스트 데이터는 `tests/`에 분리돼 있어 실제 데이터(`data/`)를 오염시키지 않는다. 실데이터에는 초기 안건 3건만 등록돼 있다.
