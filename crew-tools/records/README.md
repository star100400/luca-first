# 루루 크루 기록·문서부 보조 프로그램

기록·문서부(부서장 해온) 제작. 루카와 서브에이전트가 실제 업무에서 CLI로 직접 실행해 쓰는 도구 2종이다.
Python 3 표준 라이브러리만 필수이며, Pillow가 있으면 이미지 무결성 검사를 더 정확히 한다(설치돼 있음). 새 패키지 설치는 필요 없다.

```
crew-tools/records/
├── consistency_checker.py   # 기록 일관성 검수 게이트
├── mission_record.py        # 임무 기록 (회의록 초안·모험 일지·점검)
├── test_composite.py        # 강화 검수 프로토콜 복합 테스트 (변수 10+10, 재검사 가능)
├── README.md
├── data/
│   ├── missions.jsonl       # 임무 대장 (mission_record가 누적)
│   └── adventure_log.md     # 모험 일지 (mission_record가 누적)
└── output/
    ├── consistency_report.md / .json
    ├── mission_check_report.md
    └── missions/<임무ID>-meeting-draft.md
```

---

## 1. consistency_checker.py — 기록 일관성 검수 게이트

`roster.md` 명단(지휘부 2 + 6개 부서 × 10 = 62명), 캐릭터 시트 6개 파일의 캐릭터 섹션 수,
모델 시트 이미지 62장 존재·무결성, Notion 캐릭터 페이지 6개의 섹션·이미지를 대조해 표 형태 리포트를 만든다.
Notion 페이지에는 캐릭터 모델시트 외에 부서 단체사진(`dept-*-group-photo.webp`)이 1장씩 있으므로
모델시트와 단체사진을 구분해 센다.

개수 대조에 더해 다음도 검사한다 (강화 검수에서 추가):

- 시트 소속 부서 일치: 파일 안 캐릭터 집합이 roster의 해당 부서 명단과 정확히 같은지 (부서 간 교환 검출)
- 섹션 본문 필수 항목: 각 캐릭터 섹션에 소속·이세계 클래스·외형·성격·말투·특기 스킬·이미지 프롬프트가 있고,
  소속 표기가 파일의 부서와 맞는지, `## 이름 (가타카나)` 형식이 아닌 제목이 없는지
- 모델시트 파일명 ↔ 명단 이름 대응: 이름별 슬러그 표(`NAME_SLUGS`)로 기대 파일 집합을 만들어 누락·여분 파일 검출
- 이미지 내용 중복: SHA256이 같은 모델시트 파일 그룹 검출 (다른 캐릭터 이미지 복사본 검출)
- roster 부서 섹션 존재: 기대 부서 7개(지휘부 포함)의 제목 파싱 실패를 부서별로 보고

### 실행

```bash
cd ~/workspace/crew-tools/records
python3 consistency_checker.py                                   # 기본: Notion 포함 전체 대조
python3 consistency_checker.py --json-out output/consistency_report.json
python3 consistency_checker.py --no-notion                       # Notion 대조 생략 (행은 SKIP)
python3 consistency_checker.py --roster <경로> --sheets-dir <경로> --images-dir <경로> --out <리포트경로>
python3 consistency_checker.py --notion-fixture-dir <디렉터리>   # Notion 본문을 <디렉터리>/<페이지ID>.txt로 대신 읽음 (오프라인 검수·테스트)
```

### 입력

| 입력 | 기본값 | 형식 |
|---|---|---|
| `--roster` | `~/workspace/party/roster.md` | `### <부서>부 (10명, 확정)` 아래 `- 이름 — 역할` 줄 |
| `--sheets-dir` | `~/workspace/party/characters` | `01-command-info.md` ~ `06-ops-dwarf.md`, 캐릭터는 `## 이름 (가타카나)` 섹션 |
| `--images-dir` | `~/workspace/party/characters/images` | `*-model-sheet.webp` 파일 |
| Notion | 페이지 6개 ID 내장 | `/opt/hatch/bin/notion-cli call-tool --name notion-fetch` 로 조회. `--notion-fixture-dir` 지정 시 `<페이지ID>.txt` 파일로 대체 |

### 출력

- 표준 출력: 마크다운 대조 표 전체 + 마지막 줄 `판정: 통과/실패 (리포트: <경로>)`
- 리포트 파일(`--out`, 기본 `output/consistency_report.md`): 항목·기대·실제·판정 표, 부서별 명단 표, 불일치 목록
- `--json-out` 지정 시: `{"passed": bool, "rows": [...], "problems": [...], "roster": {...}, "sheets": {...}, "images": [...]}`

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 통과 — 모든 대조 항목 일치 |
| 1 | 실패 — 불일치 1건 이상 (리포트의 "불일치 목록" 참조). Notion fetch 실패도 실패로 처리 |
| 2 | 실행 오류 — 입력 경로 없음 등 |

---

## 2. mission_record.py — 임무 기록 도구

임무 정보(제목·부서·결과 요약)를 받아 Notion 회의록 초안 마크다운과 모험 일지 항목을 생성하고,
기록 없는 임무를 점검한다. 실제 Notion 게시는 `--post`를 줬을 때만 수행한다.

### 실행

```bash
cd ~/workspace/crew-tools/records

# 초안 생성 (게시 안 함)
python3 mission_record.py create \
  --title "임무 제목" --dept "기록·문서부" --summary "결과 요약" \
  --date 2026-12-16 --attendees "해온,지아" \
  --decisions "결정1; 결정2" --actions "후속조치1; 후속조치2"

# Notion 회의 기록 페이지 아래에 실제로 게시
python3 mission_record.py create --title "..." --dept "..." --summary "..." --post

# 기록 없는 임무 점검 / 목록
python3 mission_record.py check
python3 mission_record.py list
```

부서 이름은 `지휘부, 정보탐색부, 코드 작성부, 디자인·영상부, 기록·문서부, 음악·콘텐츠부, 운영·지원부` 중 하나여야 한다.

### 입력

| 옵션 | 필수 | 설명 |
|---|---|---|
| `--title` | ✔ | 임무 제목. 임무 ID는 `<날짜>-<제목 슬러그>`로 자동 생성 |
| `--dept` | ✔ | 담당 부서 (위 목록) |
| `--summary` | ✔ | 결과 요약 |
| `--date` | | `YYYY-MM-DD`, 기본 오늘 |
| `--attendees` | | 쉼표/세미콜론 구분 |
| `--decisions`, `--actions` | | 세미콜론 구분 |
| `--post` | | 지정 시에만 `notion-create-pages`로 게시 (부모 기본값: 회의 기록 페이지 `438229e1-2e6b-8142-802f-d0900ebc8e9d`) |
| `--out-dir`, `--ledger`, `--log` | | 초안 폴더·대장·일지 경로 변경 (`check`에서도 `--out-dir`/`--log`로 고아 기록 점검 대상 지정) |

### 출력

- 회의록 초안: `output/missions/<임무ID>-meeting-draft.md` (임무 개요·결정 사항·후속 조치·검수 흐름 포함)
- 모험 일지: `data/adventure_log.md`에 `## <날짜> — <제목>` 항목 누적
- 임무 대장: `data/missions.jsonl`에 JSON 한 줄 추가
  (`id, title, dept, summary, date, attendees, decisions, actions, created_at, status(draft/posted/post_failed), notion_url, draft_path, log_path`)
- `check`: `output/mission_check_report.md` + 표준 출력 표. 다음을 "누락"으로 보고한다 (강화 검수에서 확장):
  - 초안 파일 없음, 초안 내용 불일치(제목·날짜·부서·요약이 대장과 다름)
  - 일지 항목 없음 — 제목 부분 문자열이 아니라 `## <날짜> — <제목>` 제목줄 정확 일치와 항목 본문(초안 경로·요약·부서)으로 판정, 항목 중복도 검출
  - 대장 필드 값 무효: 부서 목록 외 값, 날짜 형식 오류, 임무 ID(`<날짜>-<슬러그>`) 불일치, 상태 값 오류, 게시 상태인데 Notion URL 형식 오류, 게시 실패 상태
  - 대장 내 중복 임무 ID
  - 고아 기록: 대장에 없는데 남은 초안 파일(`--out-dir` 기준)과 일지 항목(`--log` 기준)
- 같은 임무 ID가 이미 대장에 있으면 중복 생성하지 않고 종료 코드 2. 제목·요약이 공백이면 종료 코드 2
- 대장 행이 JSON 객체가 아니거나 JSON이 깨졌으면 크래시 없이 종료 코드 2

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 정상 — `create` 완료 / `check` 기록 누락 없음 |
| 1 | `check`에서 기록 누락 발견, 또는 `--post` 게시 실패 (초안·일지·대장은 남음) |
| 2 | 실행 오류 — 잘못된 부서/날짜, 중복 임무 ID, 대장 JSON 깨짐 등 |

---

## 테스트 기록 (2026-12-16)

- `consistency_checker.py`: 전체 실행 → 전 항목 통과, 종료 코드 0.
  최초 실행에서 Notion 페이지마다 단체사진 1장이 더 있는 것을 발견해 모델시트/단체사진 구분 카운트로 수정 후 재실행 통과.
  `--expected-total 61` 강제 불일치 시 종료 코드 1 확인.
- `mission_record.py create` (샘플 임무, `--post` 없음): 회의록 초안·모험 일지 항목·대장 1줄 생성, 종료 코드 0. 실제 Notion 게시 안 함.
- `mission_record.py check`: 정상 대장 → "기록 누락 없음" 종료 코드 0. 초안 파일을 지운 임시 대장 → 누락 1건 보고, 종료 코드 1.
- 중복 임무 ID 재등록 시도 → 종료 코드 2.

## 강화 검수 기록 (2026-12-16, 비전검사기 방식 소급 적용)

`test_composite.py`로 프로그램별 테스트 변수 10가지를 정해, 단독 결함 픽스처와
10가지 결함을 모두 심은 복합 픽스처(한 번의 실행) + 정상 픽스처(오탐 확인)로 검사했다.
실제 자산은 건드리지 않고 임시 가짜 데이터와 가짜 notion-cli로 검사한다. 재검사: `python3 test_composite.py`

- 1차 검사 (강화 전): **실패**. consistency_checker 6/10 통과 — 부서 소속 뒤바뀜(C6), 이미지 파일명 교체(C7),
  이미지 내용 중복(C8), 섹션 본문 누락(C10)을 놓침. mission_record 4/10 통과 — 공백 입력(M4), 초안 내용 훼손(M6),
  일지 부분 문자열 함정(M7), 대장 중복 ID(M8), 필드 값 무효(M9), 고아 기록(M10)을 놓침.
- 강화: 위 "개수 대조에 더해" 항목과 mission `check` 확장 항목을 구현하고, `--notion-fixture-dir` 옵션을 추가했다.
- 2차 검사: **전 변수 통과** (변수 20개 전부 단독·복합 검출, 정상 픽스처 오탐 없음, 보너스 검사 4건 통과).
  복합 실행에서 checker는 문제 21건, mission check는 기록 누락 8건으로 종료 코드 1을 냈다.
- 실제 데이터 재검증: `consistency_checker.py` 전체 실행(Notion 포함) 통과 종료 코드 0,
  `mission_record.py check` 기록 누락 없음 종료 코드 0. 실제 Notion 데이터는 변경하지 않았다(조회만).
