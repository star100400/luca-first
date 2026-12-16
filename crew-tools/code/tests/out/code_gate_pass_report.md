# code_gate 리포트 — PASS

- 검사 시각: 2026-12-16 07:56:29 UTC
- 최종 판정: **PASS** (실패 0건)

## 스크립트 검사

- ✅ `tests/ok_script.py` — 문법 정상
  - 실행: `/usr/bin/python3 tests/ok_script.py --outdir tests/out` → 종료 코드 0 (0.283s) 정상

## 출력 파일 검사

- ✅ `tests/out/ok_output.webp` — 200B, 형식 WEBP, 320x200 RGB
- ✅ `tests/out/ok_output.json` — 36B, 형식 JSON, 최상위 타입 dict, 키 2개
- ✅ `tests/out/ok_output.md` — 38B, 형식 MD, 3줄, 18자
