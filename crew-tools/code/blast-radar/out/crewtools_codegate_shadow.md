# 블래스트 레이더 리포트 — shadow

- 검사 시각: 2026-12-16 08:43:49 UTC
- 코드베이스: `/home/hatch/workspace/crew-tools/code`

## 스캔 요약

- 파일 52개, 모듈 52개, import 간선 0개, 정의 226개, 호출 지점 2512개
- 파싱 오류 파일 (스캔은 계속됨):
  - `tests/bad_syntax.py`: SyntaxError: invalid syntax (line 4)
  - `tests/fixtures/fx_bad_syntax.py`: SyntaxError: invalid syntax (line 4)
  - `blast-radar/tests/fixtures/app/broken.py`: SyntaxError: invalid syntax (line 4)
  - `blast-radar/tests/fixtures/changes/core_syntax.py`: SyntaxError: '(' was never closed (line 4)

## 대상

- 파일: `code_gate.py` (모듈 `code_gate`)

## 영향 범위

- 직접 import 파일 (0): 없음
- 전이 import 파일 (0), 최대 깊이 0
- 영향 파일 전체 (1): `code_gate.py`
- 관련 테스트 (0): 없음
- 테스트 커버리지 비율: 0.0

### 호출 지점

- `code_gate.py:185` main → `check_script` (exact)
- `code_gate.py:189` main → `run_script` (exact)
- `code_gate.py:196` main → `check_output` (exact)
- `code_gate.py:203` main → `write_reports` (exact)
- `code_gate.py:215` <module> → `main` (exact)

## 위험 점수

- **29.3/100 — LOW**

| 요인 | 점수 |
|---|---|
| affected_files_points | 4 |
| direct_importers_points | 0 |
| call_sites_points | 10 |
| depth_points | 0 |
| change_scale_points | 0.3 |
| api_break_points | 0 |
| coverage_gap_points | 15 |

## 변경 분석

- 변경 줄 수: 2 / 전체 215
- 문법: 정상
- 시그니처 변경: 없음
- 삭제된 정의: 없음
- 추가된 정의: 없음

### Diff

```diff
--- a/target
+++ b/target
@@ -1,5 +1,5 @@
 #!/usr/bin/env python3
-"""code_gate.py — 루루 크루 코드 작성부 품질 게이트.
+"""code_gate.py — 루루 크루 코드 작성부 품질 게이트 (블래스트 레이더 그림자 검증).
 
 대상 Python 스크립트(들)에 대해 다음을 검사한다.
   1. 파일 존재 여부
```

## 그림자 실행

- 판정: **PASS**
- 원본 무결성: 유지됨 (해시 f500f486f32c… → f500f486f32c…)
- 문법 검사 (code_gate.py): 정상
- 테스트 러너: smoke-import, 통과 1, 실패 0
- 스모크 import `code_gate`: 정상
