# Claim Watchtower (주장 감시탑)

루루 크루 정보탐색부 도구. 보고서에 인용된 주장이 시간이 지나도 여전히 유효한지 감시한다.
주장을 SQLite 레지스트리에 등록하고 근거의 스냅샷 해시를 봉인한 뒤, 재검증 시
**해시 변경 · 링크 사망 · 유효기간 만료 · 논문 철회**를 탐지해 영향을 받는 보고서
경고 목록을 만든다. 조사 과정 전체는 **재현성 캡슐**(SHA-256 봉인 해시 포함 JSON/마크다운)로 봉인할 수 있다.

- 본체: `watchtower.py` (Python 3 표준 라이브러리만 사용)
- 레지스트리: SQLite (`--db`로 경로 지정, 기본 `watchtower.db`)
- 철회 연동: `../hunter/hunter.py retraction-check` 서브프로세스 호출 (exit 1 = 철회·정정)

## 빠른 시작

```bash
cd ~/workspace/crew-tools/info/watchtower

# 1) 주장 등록 (근거 스냅샷 해시가 자동 저장된다)
python3 watchtower.py register \
  --claim "핵심 수치는 42이다" \
  --url "https://example.com/report" \
  --report "2026 시장 보고서" \
  --volatility 중 --valid-days 30

# 2) 재검증 (해시 diff · 링크 사망 · 만료 · 철회)
python3 watchtower.py check            # 전체 검사
python3 watchtower.py check 3          # 주장 #3만 검사
python3 watchtower.py check --due      # 재검증 시기가 지난 주장만

# 3) 영향받는 보고서 경고 목록
python3 watchtower.py warnings
python3 watchtower.py warnings --format json -o warnings.json

# 4) 재현성 캡슐 봉인 + 검증
python3 watchtower.py capsule -o capsule-20261216 --format both
python3 watchtower.py verify-capsule capsule-20261216.json
```

## 서브커맨드

| 명령 | 설명 |
|---|---|
| `init` | 레지스트리(DB) 초기화 (다른 명령도 자동 초기화함) |
| `register` | 주장 등록 + 근거 스냅샷 해시 저장. `--claim`(필수), `--url` 또는 `--evidence-file`(필수), `--doi`, `--volatility 고/중/저`, `--report`, `--valid-days`/`--valid-until`, `--no-snapshot` |
| `list` | 주장 목록. `--report`, `--status`, `--json` 필터 |
| `show <ID>` | 주장 상세 (스냅샷·검증 로그 포함). `--json` |
| `snapshot <ID>` | 근거를 다시 가져와 기준 해시를 새로 설정 (변경된 본문을 명시적으로 수용할 때). 철회·정정 상태는 지우지 않는다 |
| `check [ID]` | 재검증. `--report`, `--due`, `--no-retraction`, `--hunter-path`, `--hunter-mock-file`(테스트용) |
| `warnings` | 영향받는 보고서 경고 목록 (마크다운/JSON). `-o` 파일 출력 |
| `capsule [ID]` | 재현성 캡슐 생성. `--report`, `--format json/md/both`, `-o` |
| `verify-capsule <파일>` | 캡슐 봉인 해시 검증 (변조 탐지). JSON 캡슐 대상 |

모든 명령에 `--db <경로>`(전역 옵션, 서브커맨드 앞)와 `--now YYYY-MM-DD`(기준일 오버라이드, 테스트·소급 검사용)를 쓸 수 있다.

## 핵심 규칙

- **변동성 등급**: 고 = 기본 유효기간 7일·재검증 간격 1일, 중 = 30일·7일, 저 = 180일·30일. `--valid-days`/`--valid-until`로 덮어쓸 수 있다.
- **만료 경계**: `valid_until` 당일은 아직 유효하고, 다음 날부터 만료다.
- **해시**: 정규화 본문(HTML 태그 제거 + 공백 접기)의 SHA-256을 기준 해시로 쓴다. 공백만 바뀐 경우는 변경으로 보지 않으며, 원본 해시도 함께 저장된다.
- **링크 사망**: HTTP 404/410/451과 로컬 근거 파일 없음은 `dead`. 그 외 4xx/5xx·연결 오류·타임아웃은 크래시가 아니라 `inconclusive`(판정불가)로 기록하고 기준 해시를 보존한다.
- **철회**: DOI가 있는 주장은 hunter `retraction-check`를 호출한다. hunter를 찾을 수 없으면 판정불가로 기록하고 계속 진행한다.
- **중복 방지**: 같은 주장 본문 + 근거 URL + 보고서 조합은 중복 등록을 거부한다(exit 2).
- **상태 우선순위**: 철회 > 링크 사망 > 정정 > 만료 > 근거 변경 > 판정불가 > 정상.
- **경고 목록**: 마지막 검사의 경고 사유에 현재 시점 만료 재계산을 더해, 만료·변경·사망·철회·정정된 주장을 인용하는 보고서만 묶어 보여준다. 판정불가 주장은 별도 "확인 필요" 절에 나온다.

## 종료 코드 (검수 게이트)

| 코드 | 의미 |
|---|---|
| 0 | 정상 — 경고 없음 / 캡슐 무결 |
| 1 | 경고 있음 (만료·변경·링크 사망·철회·정정) / 캡슐 변조 |
| 2 | 사용법·입력·파일 오류 (중복 등록, 잘못된 등급/날짜, 없는 ID 등) |
| 3 | 경고는 없으나 판정불가 있음 (네트워크 실패 등) |

## 재현성 캡슐

`capsule`은 주장·근거·스냅샷 해시 이력·검증 로그 전체를 하나의 파일로 봉인한다.
`capsule_hash`는 `capsule_hash`/`seal` 키를 제외한 페이로드의 canonical JSON
(키 정렬, 공백 없는 직렬화)에 대한 SHA-256이다. 내용이 1글자라도 바뀌면
`verify-capsule`가 불일치를 탐지한다. 마크다운 캡슐에도 같은 봉인 해시가
표기되지만, 기계 검증은 JSON 캡슐로 한다.

## 테스트 (강화 검수 프로토콜)

```bash
python3 test_composite.py
```

변수 10종을 하나의 복합 시나리오로 검사한다: 정상 등록·기준 해시·변동성 기본
유효기간(V1), 본문 변경 탐지(V2), 공백 변경 오탐 없음(V3), 만료 경계(V4),
링크 사망(V5), hunter 철회 연동 전이(V6), 네트워크 실패 우아 처리(V7),
영향 보고서 경고 목록 정확성(V8), 캡슐 봉인·변조 탐지(V9), 입력 무결성
방어(V10). 하나라도 실패하면 exit 1이며, 기능 강화 후 전체를 재검사해야 한다.

## 샘플

`samples/`에 실제 네트워크 실행 결과가 있다: `demo.db`(레지스트리),
`demo-warnings.md`(경고 목록), `demo-capsule.json`/`demo-capsule.md`(봉인 캡슐).
실전 데모에서는 example.com 정상 해시 확인, 실제 HTTP 404 링크 사망 탐지,
Wakefield 1998 논문(DOI 10.1016/S0140-6736(97)11096-0)의 실제 철회 탐지까지 확인했다.

## 한계

- 본문 해시는 서버가 반환한 HTML 텍스트 기준이다. 자바스크립트로 렌더링되는 내용은 잡히지 않을 수 있다.
- 동적 페이지(광고·타임스탬프 등)는 정규화 후에도 해시가 바뀔 수 있다. 그런 근거는 변동성 "고"로 등록하고, 변경 경고를 사람이 확인한 뒤 `snapshot`으로 재기준을 잡는 운용을 권장한다.
- 철회 검사는 Crossref/OpenAlex 기반 hunter 판정에 의존한다. 판정불가(exit 3)는 "철회 없음"이 아니라 "확인 못 함"이다.
