# 재현성 캡슐 (Claim Watchtower)

- 생성: 2026-12-16 17:43:11 KST
- 도구: claim-watchtower v1.0.0
- 범위: 전체 레지스트리
- 주장 수: 3건
- **봉인 해시 (capsule_hash): `757bec01f90e24b877acf08bbec0c948030bbe9ae1889417138fcf0204864504`**
- 검증: `watchtower.py verify-capsule <캡슐.json>` (JSON 캡슐이 봉인 검증 대상)

## 주장 #1: Example Domain 페이지가 존재한다

- 소속 보고서: 실전데모보고서
- 근거 URL: https://example.com
- DOI: (없음)
- 변동성: 저 (low)
- 유효기간: 2026-12-16 ~ 2027-03-16
- 상태: 정상 (ok)
- 기준 해시: `06fe21c5fbf716d5b7fc1ef87cd418a375d9523ad36a951a1e3182a8f42526af` (기준 설정: 2026-12-16 17:42:57 KST)
- 등록: 2026-12-16 17:42:57 KST / 마지막 검사: 2026-12-16 17:43:04 KST

### 스냅샷 해시 이력

| # | 시각 | 출처 | HTTP | 정규화 해시 | 원본 해시 | 길이 | 기준 | 오류 |
|---|---|---|---|---|---|---|---|---|
| 1 | 2026-12-16 17:42:57 KST | https://example.com | 200 | `06fe21c5fbf716d5…` | `25ddf2c883e0d195…` | 577 | ★ |  |
| 3 | 2026-12-16 17:43:04 KST | https://example.com | 200 | `06fe21c5fbf716d5…` | `25ddf2c883e0d195…` | 577 |  |  |

### 검증 로그

| 시각 | 검사 | 결과 | 상세 |
|---|---|---|---|
| 2026-12-16 17:43:04 KST | expiry | ok | 유효기간 내: valid_until=2027-03-16, 검사일=2026-12-16 |
| 2026-12-16 17:43:04 KST | link | ok | 근거 접근 정상 (https://example.com) |
| 2026-12-16 17:43:04 KST | hash | ok | 정규화 해시 일치 (공백 등 사소한 차이는 무시됨) |
| 2026-12-16 17:43:04 KST | retraction | skipped | DOI 없음 — 철회 검사 대상 아님 |

## 주장 #2: 없는 페이지의 수치를 인용한다

- 소속 보고서: 실전데모보고서
- 근거 URL: https://example.com/watchtower-no-such-page-404
- DOI: (없음)
- 변동성: 중 (medium)
- 유효기간: 2026-12-16 ~ 2027-01-15
- 상태: 링크 사망 (dead)
- 기준 해시: `(없음)` (기준 설정: -)
- 등록: 2026-12-16 17:43:00 KST / 마지막 검사: 2026-12-16 17:43:04 KST

### 스냅샷 해시 이력

| # | 시각 | 출처 | HTTP | 정규화 해시 | 원본 해시 | 길이 | 기준 | 오류 |
|---|---|---|---|---|---|---|---|---|
| 2 | 2026-12-16 17:43:00 KST | https://example.com/watchtower-no-such-page-404 | 404 | `-…` | `-…` | - |  | HTTP 404: https://example.com/watchtower-no-such-page-404 |
| 4 | 2026-12-16 17:43:04 KST | https://example.com/watchtower-no-such-page-404 | 404 | `-…` | `-…` | - |  | HTTP 404: https://example.com/watchtower-no-such-page-404 |

### 검증 로그

| 시각 | 검사 | 결과 | 상세 |
|---|---|---|---|
| 2026-12-16 17:43:04 KST | expiry | ok | 유효기간 내: valid_until=2027-01-15, 검사일=2026-12-16 |
| 2026-12-16 17:43:04 KST | link | dead | HTTP 404: https://example.com/watchtower-no-such-page-404 |
| 2026-12-16 17:43:04 KST | hash | skipped | 링크 사망으로 해시 비교 불가 |
| 2026-12-16 17:43:04 KST | retraction | skipped | DOI 없음 — 철회 검사 대상 아님 |

## 주장 #3: MMR 백신과 자폐 연관 (Wakefield 1998)

- 소속 보고서: 실전데모보고서
- 근거 URL: https://doi.org/10.1016/S0140-6736(97)11096-0
- DOI: 10.1016/S0140-6736(97)11096-0
- 변동성: 고 (high)
- 유효기간: 2026-12-16 ~ 2026-12-23
- 상태: 철회 (retracted)
- 기준 해시: `e55fb1a1d731153e943b68844af12dcce8bfac917c98ffdea64c80da0607dd47` (기준 설정: 2026-12-16 17:43:04 KST)
- 등록: 2026-12-16 17:43:01 KST / 마지막 검사: 2026-12-16 17:43:04 KST

### 스냅샷 해시 이력

| # | 시각 | 출처 | HTTP | 정규화 해시 | 원본 해시 | 길이 | 기준 | 오류 |
|---|---|---|---|---|---|---|---|---|
| 5 | 2026-12-16 17:43:04 KST | https://doi.org/10.1016/S0140-6736(97)11096-0 | 200 | `e55fb1a1d731153e…` | `5d950e1085f4393a…` | 2671 | ★ |  |

### 검증 로그

| 시각 | 검사 | 결과 | 상세 |
|---|---|---|---|
| 2026-12-16 17:43:04 KST | expiry | ok | 유효기간 내: valid_until=2026-12-23, 검사일=2026-12-16 |
| 2026-12-16 17:43:04 KST | link | ok | 근거 접근 정상 (https://doi.org/10.1016/S0140-6736(97)11096-0) |
| 2026-12-16 17:43:04 KST | hash | ok | 기준 해시가 없어 이번 본문을 기준 해시로 신규 설정 |
| 2026-12-16 17:43:04 KST | retraction | retracted | DOI 10.1016/S0140-6736(97)11096-0 — [retraction-check] 판정: retracted — Crossref updated-by: correction (10.1016/s0140-6736(04)15715-2); Crossref updated-by: retraction (10.1016/s0140-6736(10)60175-4); OpenAlex is_retracted=true |

## 봉인 방식

- 이 캡슐은 조사 시점의 주장·근거·스냅샷 해시·검증 로그를 봉인한 재현성 기록이다.
- capsule_hash는 capsule_hash/seal 키를 제외한 전체 페이로드의 canonical JSON(SHA-256)이다.
- 해시는 정규화 본문(HTML 태그 제거 + 공백 접기) 기준이며 원본 해시도 함께 기록된다.
- 만료 판정: 검사일이 valid_until 다음 날부터 만료 (당일은 유효).
