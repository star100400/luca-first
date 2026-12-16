# 탐색 보고서: example.com 도메인 조사

- 작성: 2026-12-16 16:49:31 KST
- 원본 로그: `tests/demo.log.md`
- 수집 항목: 2건

## 요약

<!-- 핵심 결론 3줄 이내로 작성 -->

## 출처 목록

| # | 수집 일시 | 쿼리 | URL |
|---|---|---|---|
| 1 | 2026-12-16 16:49:31 KST | example.com 용도 | https://example.com |
| 2 | 2026-12-16 16:49:31 KST | httpbin redirect 테스트 | https://httpbin.org/redirect/1 |

## 발견 사항

### 1. example.com 용도

- 출처: https://example.com (수집 2026-12-16 16:49:31 KST)
- 스니펫: "This domain is for use in documentation examples without needing permission."
- 메모: IANA 예약 도메인
- 분석: <!-- 이 출처가 말하는 바, 신뢰도 평가 -->

### 2. httpbin redirect 테스트

- 출처: https://httpbin.org/redirect/1 (수집 2026-12-16 16:49:31 KST)
- 스니펫: "302 리다이렉트 후 /get 도착"
- 분석: <!-- 이 출처가 말하는 바, 신뢰도 평가 -->

## 결론

<!-- 질문에 대한 답과 근거, 남은 불확실성 -->

## 검수 체크리스트

- [ ] 모든 주장에 출처 URL이 붙어 있는가
- [ ] 인용 문장이 실제 페이지 본문에 있는가 (`source_checker.py` 실행)
- [ ] 404·리다이렉트 링크가 없는가
- [ ] 상충하는 출처가 있으면 양쪽을 다뤘는가
