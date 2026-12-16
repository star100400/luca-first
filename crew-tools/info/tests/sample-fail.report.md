# 출처 검증 리포트: sample-fail.md

- 검사 일시: 2026-12-16 16:49:16 KST
- 원본 파일: `tests/sample-fail.md`
- URL: 3건 (정상 2, 실패 1)
- 인용 문장: 2건 (확인 1, 출처에 없음 1)
- **판정: ❌ 실패** (종료 코드 1)

## URL 점검

| 상태 | URL | 최종 URL | 리다이렉트 | 비고 |
|---|---|---|---|---|
| ✅ 200 | https://example.com | https://example.com/ | - | 줄 4 |
| ❌ 404 | https://example.com/this-page-does-not-exist-12345 | https://example.com/this-page-does-not-exist-12345 | - | 줄 8 |
| ✅ 200 | http://example.com | http://example.com/ | - | 줄 9 |

## 인용 문장 대조

| 결과 | 인용 문장 | 줄 | 확인된 출처 |
|---|---|---|---|
| ✅ 확인됨 | "This domain is for use in documentation examples without needing permission" | 3 | https://example.com/ |
| ❌ **출처에 없는 주장** | "이 문장은 어떤 출처에도 존재하지 않는 지어낸 주장이다" | 6 | (어느 페이지 본문에서도 발견 안 됨) |

## 판정 기준

- URL: 최종 HTTP 상태 400 이상이거나 연결/타임아웃 오류면 실패. 리다이렉트(3xx 경유) 자체는 실패가 아니며 최종 URL을 기록한다.
- 인용: 따옴표(" ", “ ”, 「 」, 『 』) 문장이 검사한 페이지 본문 중 하나에 정규화(대소문자·공백 무시) 기준으로 존재해야 한다. 없으면 "출처에 없는 주장"으로 실패.
- 주의: 본문 대조는 서버가 반환한 HTML 텍스트 기준이다. 자바스크립트로 렌더링되는 내용은 잡히지 않을 수 있다.
