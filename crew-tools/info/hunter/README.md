# Falsification Hunter (반증 헌터)

루루 크루 정보탐색부 산하 반증 헌터대(카엘·세라·바인, 최종 판정 가온)의 CLI 도구.
주장을 확인하는 게 아니라 **틀렸다고 증명하려 시도**하고, 반증 시도를 견뎌낸 주장만
"생존"으로 남긴다. Python 3 표준 라이브러리 + `requests`(없으면 urllib 자동 폴백).

작업 위치: `~/workspace/crew-tools/info/hunter/`
운영 규칙 전문: [`HUNTER_PROTOCOL.md`](HUNTER_PROTOCOL.md)

---

## 사용법

```bash
cd ~/workspace/crew-tools/info/hunter

# 1) 주장 목록 → 헌터 임무 파일 (반증 조건 사전 등록 + 쿼리 5종 생성)
python3 hunter.py hunt-plan 주장목록.md --output 임무.json
python3 hunter.py hunt-plan 주장목록.json --output 임무.json

# 2) DOI·제목 철회·정정 조회 (Crossref + OpenAlex)
python3 hunter.py retraction-check --doi "10.1016/S0140-6736(97)11096-0"
python3 hunter.py retraction-check --title "논문 제목" --output 철회검사.json

# 3) 헌터 탐색 결과 → 생존 보고서
python3 hunter.py survival-report 헌터결과.json --mission 임무.json --output 생존보고서.md
```

한 줄 요약: `hunt-plan`으로 임무를 만들고 → 헌터가 블라인드로 탐색한 결과를 JSON으로 모아 → `survival-report`로 생존/반박/판정불가를 확정한다.

### hunt-plan — 임무 생성

- 입력: 마크다운(목록 항목 `-`/`1.`/`##` 제목이 주장) 또는 JSON(`{"claims": [...]}` 또는 목록).
  JSON 주장은 문자열 또는 `{"claim": ..., "doi": ..., "title": ..., "source_count": ...}` 객체.
  DOI는 본문에서 자동 추출한다(괄호 포함 DOI도 정확히 추출).
- 출력: 임무 JSON — 주장별 반증 조건("이 주장이 틀렸다면 어떤 증거가 있어야 하는가", 사전 등록),
  반증 쿼리 5종(부정/대안 가설/기저율/철회·정정/재현 실패), 담당 헌터, 위험 플래그
  (단일 출처, 기저율 미제시, DOI 존재 등), 탐색 범위 기준(생존에 쿼리 4종·탐색 10건 이상 필요).

### retraction-check — 철회·정정 조회

- Crossref(`api.crossref.org/works/{doi}`, 제목 검색 시 `query.bibliographic`)와
  OpenAlex(`api.openalex.org/works/doi:{doi}`, 제목 검색 시 `works?search=`)를 함께 조회한다.
- 판정: `clean`(철회·정정 없음) / `retracted` / `corrected` / `not_found`(양쪽 미발견, 실재 미확인) /
  `network_error`(조회 불가). 네트워크 실패는 트레이스백 없이 메시지와 전용 종료 코드로 알린다.
- `--mock-file <JSON>`: 테스트용 모킹 응답(`{"crossref": ..., "openalex": ..., "network_error": true}`).
  네트워크를 타지 않아 오프라인 재검사가 가능하다.

### survival-report — 생존 보고서

- 입력: 헌터 결과 JSON들(`{"results": [...]}` 또는 단일 객체/목록). 스키마는 프로토콜 문서 참조.
- 출력: 마크다운 보고서 — 요약 게이트 판정, 주장별 판정·사유, 사전 등록 반증 조건,
  탐색 범위(쿼리 종수·탐색 건수·지지/반박 건수), 반증 시도 로그(쿼리·탐색 건수·결과·증거 URL).
- 판정: **반박됨**(철회/주장을 무너뜨리는 정정/재현 실패 2건 이상·성공 0/기저율 모순/
  실재 미확인+지지 0/독립 반박 2건 이상), **생존**(쿼리 4종+탐색 10건 이상 수행하고도 하드 반증 없음),
  **판정불가**(탐색 부족·네트워크 실패·단일 출처 미확인·증거 충돌).

## 종료 코드 (검수 게이트)

| 커맨드 | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| hunt-plan | 임무 생성 성공 | 유효한 주장 없음(빈 목록) | 사용법/파일 오류(깨진 입력) | — |
| retraction-check | 철회·정정 없음 | 철회·정정 발견 | 사용법 오류 | 네트워크 실패/미발견(판정불가) |
| survival-report | 전 주장 생존 | 반박된 주장 있음 | 사용법/파일 오류 | 반박은 없으나 판정불가 있음 |

## 프로토콜 요약

- **블라인드 원칙**: 헌터는 원 결론·보고서 본문을 보지 못하고 주장 + 반증 조건 + 쿼리만 받는다.
- **역할 분리**: 카엘(반증 설계·부정), 세라(추적·철회·재현), 바인(대안 가설·기저율). 최종 판정은 부서장 가온.
- **서브에이전트 운용**: 루카가 임무 파일에서 주장별 블라인드 패킷만 잘라 헌터 서브에이전트에게 전달하고,
  결과 JSON을 취합해 생존 보고서를 만든다. 상세 절차·임무 문구 예시는 `HUNTER_PROTOCOL.md` 5장.

## 샘플 (전체 흐름 데모)

`samples/`에 실행 완료된 데모가 있다.

```bash
python3 hunter.py hunt-plan samples/sample_claims.md --output samples/sample_mission.json
python3 hunter.py survival-report samples/sample_results.json --mission samples/sample_mission.json --output samples/sample_survival_report.md
# 결과: 생존 1(지구 공전) / 반박됨 1(MMR 논문 — 실제 API 철회 확인) / 판정불가 1(허브차 단일 출처), 종료 코드 1
```

- `sample_claims.md` — 주장 3건 (마크다운 입력 예시)
- `sample_mission.json` — hunt-plan 출력 (반증 조건·쿼리 5종)
- `sample_results.json` — 헌터 결과 예시 (C1 철회 판정은 실제 Crossref/OpenAlex 조회 결과 반영)
- `sample_survival_report.md` — 생존 보고서 출력

## 강화 검수 이력

`test_composite.py`가 변수 10종을 하나의 복합 문제(주장 7건 혼합 + 엣지 케이스)로 만들어
한 번에 전부 걸러내는지 검사한다. 네트워크 의존 변수는 모킹으로 재현한다.

```bash
python3 test_composite.py   # 종료 코드 0 = 전 변수 통과
```

| 변수 | 내용 | 기대 결과 |
|---|---|---|
| V1 | 철회된 논문 주장 탐지 (괄호 DOI 추출 포함) | retraction-check exit 1, 반박됨 |
| V2 | 지어낸 주장 반증 (가짜 DOI) | 미발견 exit 3, 반박됨 |
| V3 | 참인 주장 생존 (오탐 방지) | clean exit 0, 생존, 단독 게이트 exit 0 |
| V4 | 기저율 무시 주장 (복권 생존자 편향) | 사전 플래그 + 반박됨 |
| V5 | 단일출처 주장 (블로그 체험담) | 사전 플래그 + 판정불가(생존 금지) |
| V6 | 재현 실패 사례 (점화 효과) | 반박됨 |
| V7 | 빈 주장 목록 (JSON/MD) | hunt-plan exit 1 |
| V8 | 깨진 입력 (깨진 JSON/없는 파일/사용법) | exit 2, 트레이스백 없음 |
| V9 | 네트워크 실패 처리 | exit 3, 우아한 메시지 |
| V10 | 판정불가 처리 (탐색 부족+네트워크 실패) | 판정불가, 단독 게이트 exit 3 |

검수 차수:

- **1차 (2026-12-16)**: 복합 검사 10/10 통과. 이후 전체 흐름 데모에서 괄호 포함 DOI
  (`10.1016/S0140-6736(97)11096-0`) 추출이 `)`에서 절단되는 버그를 발견.
- **2차 (2026-12-16)**: DOI 추출 강화(짝 맞는 괄호 보존, 핵심 구에서 DOI 표기 제거) +
  V1에 괄호 DOI 회귀 검사를 추가해 전체 재검사 → **10/10 통과**.
- **실제 API 스모크 (2026-12-16)**: Wakefield DOI → `retracted` exit 1
  (Crossref updated-by retraction `10.1016/s0140-6736(10)60175-4`, OpenAlex `is_retracted=true`);
  `10.1038/nature12373` → `clean` exit 0; 가짜 DOI `10.9999/fake.2026.001` → `not_found` exit 3;
  제목 검색(Wakefield 논문 제목) → `retracted` exit 1. 기록: `tests/live_*.json`.

생성 파일: `tests/composite-work/`(복합 검사 작업 폴더, `composite_summary.json`에 변수별 결과),
`tests/live_wakefield.json`, `tests/live_clean.json`.
