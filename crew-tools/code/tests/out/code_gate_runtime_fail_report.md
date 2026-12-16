# code_gate 리포트 — FAIL

- 검사 시각: 2026-12-16 07:49:24 UTC
- 최종 판정: **FAIL** (실패 2건)

## 스크립트 검사

- ✅ `tests/runtime_fail.py` — 문법 정상
  - 실행: `/usr/bin/python3 tests/runtime_fail.py` → 종료 코드 3 (0.103s) 실패
  - 실행 오류: 종료 코드 3 (기대 0)
  - stderr 끝부분: `실행 중 오류 발생`

## 출력 파일 검사

- ❌ `tests/out/does_not_exist.webp` — NoneB, 형식 None, 
  - 오류: 출력 파일이 없음

## 실패 목록

- tests/runtime_fail.py: 실행 실패 — 종료 코드 3 (기대 0)
- tests/out/does_not_exist.webp: 출력 검증 실패 — 출력 파일이 없음
