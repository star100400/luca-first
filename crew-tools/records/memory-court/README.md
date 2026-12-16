# 기억 충돌 재판소 (Memory Court)

루루 크루 기록·문서부 특화 기능. `MEMORY.md`와 기록 파일들에서 고위험 속성
(날짜·수치·상태·식별자) 주장을 속성-값 형태로 추출하고, 같은 속성에 서로
다른 값이 기록된 충돌을 탐지해 사건 파일(양쪽 증거·원문 인용)을 만든다.
판결(채택 값·근거·행동 변화)은 판례로 저장되어 같은 충돌이 재발하면
자동으로 참조되고, "왜 바뀌었고 행동이 어떻게 달라지는가"를 담은
changelog를 생성한다.

Python 3 표준 라이브러리만 사용한다. 입력 파일은 읽기 전용으로만 읽는다.

```
records/memory-court/
├── court.py            # 본체 CLI (scan/cases/show/verdict/precedents/claims/changelog)
├── test_composite.py   # 강화 검수 프로토콜 복합 테스트 (변수 10종)
├── README.md
├── data/
│   ├── precedents.jsonl   # 판례 (지문 -> 채택 값·근거·행동 변화)
│   ├── verdicts.jsonl     # 판결 기록 (changelog 원본)
│   ├── latest_scan.json   # 최신 스캔 (주장+충돌)
│   └── scans/scan-*.json  # 스캔 스냅샷 (changelog의 스캔 간 차이 비교용)
├── cases/CASE-*.md        # 사건 파일 (최신 스캔 기준으로 동기화)
└── output/
    ├── claims.json        # 추출된 주장 전체
    ├── scan_report.md     # 스캔 리포트 (충돌 표 + 속성별 요약)
    └── CHANGELOG.md       # 변경 이력
```

---

## 사용법

```bash
cd ~/workspace/crew-tools/records/memory-court

# 1) 스캔: 주장 추출 + 충돌 탐지 + 사건 파일 생성 (기본 입력: MEMORY.md, roster.md, elite-agents.md)
python3 court.py scan
python3 court.py scan --files ~/MEMORY.md ~/workspace/party/roster.md --json

# 2) 사건 목록·상세
python3 court.py cases
python3 court.py cases --status open
python3 court.py show --case CASE-48a83796cab8

# 3) 판결 기록 (판례로 저장되어 같은 충돌 재발 시 자동 적용)
python3 court.py verdict --case CASE-48a83796cab8 --adopt completed \
  --reason "복합 검사 10/10 통과 기록이 최신 근거다" \
  --action "이후 보고에서는 반증 헌터를 완성 상태로 표기한다"
# 충돌 값 목록에 없는 제3의 값을 채택할 때만 --allow-new

# 4) 판례·주장 조회
python3 court.py precedents
python3 court.py claims --attr crew.

# 5) 변경 이력 생성 (판결 이력 + 스캔 간 미판결 변경 감지)
python3 court.py changelog
```

종료 코드: `0`=정상(미결 충돌 없음/명령 성공), `1`=판례 없는 충돌 존재,
`2`=실행 오류(입력 없음·깨진 데이터·잘못된 판결 입력).

---

## 주장 추출 (고위험 속성부터 좁게)

오탐 방지를 위해 좁은 패턴 등록부로만 추출한다. 추출 속성은 다음과 같다.

| 속성 | 종류 | 예 |
|---|---|---|
| `crew.grand_total` / `crew.base_total` / `crew.total_excluding_command` / `crew.dismissed_count` / `crew.hunter_count` / `crew.dept_count` / `crew.per_dept_count` / `crew.sheet_image_count` | 수치 | 크루 총원 65명, 전 인원 62명 |
| `dept.<부서>.member_count` / `dept.<부서>.leader` | 수치·식별자 | 정보탐색부 (10명), 부서장 가온 |
| `elite.count` / `elite.members` / `elite.rules_count` | 수치·집합 | 정예 요원 7명, 요원 명단 |
| `ops.concurrent_range` / `ops.elite_concurrent_range` | 범위 | 동시 가동 20~25명 |
| `rules.count` | 수치 | 운영 규칙 8개 (표기) vs 번호 목록 개수 (파생) |
| `feature.<기능>.status` / `feature.special_count` / `feature.planned_count` | 상태·수치 | 반증 헌터 완성/진행 중 |
| `service.<서비스>.status` | 상태 | Gmail 연결됨, Shop Pay 승인 대기 |
| `account.primary_email` / `account.notion_email` | 식별자 | 주 Google 계정, Notion 계정 |
| `notion_page.<제목>.id` | 식별자 | Notion 페이지 UUID |
| `role.파티장` / `role.부대장`, `party.name`, `assistant.name` | 식별자 | 루안은 파티장 |
| `species.<부서>` | 식별자 | 코드 작성부 수인족 |
| `event.<사건>.date` / `recruit.<이름>.date` | 날짜 | 체제 전환일, 모집일 |

### 오탐 방지 장치

- **정규화**: 날짜 형식(`2026-12-16`/`2026.12.16`/`2026년 12월 16일`),
  띄어쓰기(`62 명`), 이메일 대소문자, 상태 동의어(완성=완료), 범위 표기
  (`20~25`=`20-25`)를 같은 값으로 본다.
- **과거 서술 제외**: "처음에 남의 계정으로 연결돼 있었으나 다시 연결했다"
  같은 서술은 과거 값을 `historical` 주장으로 보존하되 충돌 대상에서 뺀다.
- **인물 등록부 필터**: 역할·부서장·모집 추출은 `consistency_checker`의
  이름 등록부에 있는 인물만 받는다 ("최종 검수는 부대장 루카가 한다"의
  '검수'를 부대장으로 오인하지 않는다). 조사 붙은 이름(`루카로`, `가온이`)은
  등록부 기준으로 정규화한다.
- **맥락 한정**: 부서 수는 구성·총량 맥락에서만 받고("5개 부서 동시 병렬"
  같은 부분 언급 제외), 총합 파생 주장은 6개 부서 명단이 모두 있는
  완전한 roster에서만 낸다.
- **무효 값 분리**: 존재하지 않는 날짜(`2026-13-40`)나 역전된 범위는
  값 충돌과 분리해 무효 값 사건으로 만든다.

### 기존 도구 연동

`../consistency_checker.py`의 `parse_roster`를 재사용해 roster 명단에서
부서별 실제 인원·기본 총원·헌터 총원을 파생 주장으로 만든다. 표기 인원과
명단 실제 인원이 다르면 같은 속성(`dept.<부서>.member_count` 등)에서
충돌로 탐지된다. 인물 등록부도 같은 파일의 `NAME_SLUGS`를 재사용한다.

## 충돌·사건·판례

- 충돌은 속성별로 현재 주장의 정규화 값이 2개 이상일 때 성립한다.
- 사건 ID는 속성+값 조합의 지문(SHA256 앞 12자리)으로 만들어 재스캔해도
  안정적이다. 사건 파일에는 값별 주장 수, 원문 인용, 파일·행 위치,
  적용 판례와 판결 기록란이 들어간다.
- 판결은 `verdict` 명령으로 기록한다. 채택 값이 충돌 값 목록에 없으면
  거부되며(오타 방지), 제3의 값은 `--allow-new`로만 허용한다.
- 판례는 지문 단위로 저장된다. 문구가 바뀌어도 값 조합이 같으면 판례가
  재사용되고, 값 조합이 달라지면 관련 판례로만 참조 표시된다.
- `scan` 게이트: 판례 없는 충돌이 하나라도 있으면 종료 코드 1.

## changelog

`changelog` 명령은 판결 기록에서 "채택 값 / 왜 바뀌었는가 / 행동 변화"를
시간순으로 정리하고, 최근 두 스캔을 비교해 판결로 설명되지 않는
미판결 변경을 표시한다.

---

## 검수 이력 (강화 검수 프로토콜)

- 사전 스모크(실제 `MEMORY.md`·`roster.md`·`elite-agents.md`): 오탐 3건 발견
  (이메일 뒤 조사 흡수, 비인물 주어의 부대장 오인, 부분 언급의 부서 수 오인)
  + 공백 포함 부서명(`코드 작성부`) 추출 누락 → 추출기 강화 후 오탐 0건.
- 복합 검사 변수 10종 (`test_composite.py`): 1차 실행 10/10 통과.
  - V1 수치 충돌(총원·기본 총원·부서 인원 파생·규칙 수 파생), V2 날짜 충돌,
    V3 표기 차이 오탐 방지(날짜 형식·범위·띄어쓰기·이메일 대소문자·상태 동의어),
    V4 상태 충돌(기능 2종·Gmail), V5 식별자 충돌(이메일·부서장),
    V6 역사적 서술 오탐 방지, V7 사건 파일·주장 구조 품질,
    V8 판결·판례 재사용(문구 변경 후 유지, 전건 판결 시 게이트 통과),
    V9 changelog(왜·행동 변화·스캔 간 미판결 변경), V10 깨진 입력·빈 입력·무효 값.
- 실제 데이터 현재 충돌 3건: `feature.hunter.status`(완성 vs 진행 중),
  `feature.identity_lock.status`(완성 vs 진행 중), `rules.count`(8 vs 11).
  판결은 루카·루안의 결정 사항이라 기록하지 않았다.
