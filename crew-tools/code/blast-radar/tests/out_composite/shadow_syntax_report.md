# 블래스트 레이더 리포트 — shadow

- 검사 시각: 2026-12-16 08:44:12 UTC
- 코드베이스: `/home/hatch/workspace/crew-tools/code/blast-radar/tests/fixtures/app`

## 스캔 요약

- 파일 15개, 모듈 15개, import 간선 10개, 정의 21개, 호출 지점 19개
- 파싱 오류 파일 (스캔은 계속됨):
  - `broken.py`: SyntaxError: invalid syntax (line 4)

## 대상

- 파일: `core.py` (모듈 `core`)

## 영향 범위

- 직접 import 파일 (3): `mid.py`, `tests/test_core.py`, `user.py`
- 전이 import 파일 (5), 최대 깊이 2
- 영향 파일 전체 (6): `core.py`, `mid.py`, `tests/test_core.py`, `tests/test_mid.py`, `top.py`, `user.py`
- 관련 테스트 (2): `tests/test_core.py`, `tests/test_mid.py`
- 테스트 커버리지 비율: 0.5

### 호출 지점

- `mid.py:6` compute → `plus` (exact)
- `user.py:6` go → `Engine` (exact)
- `user.py:7` go → `e.ignite` (unique-name)
- `tests/test_core.py:8` test_add → `core.add` (exact)
- `tests/test_core.py:11` test_ignite → `core.Engine().ignite` (unique-name)
- `tests/test_core.py:11` test_ignite → `core.Engine` (exact)

## 위험 점수

- **65.3/100 — HIGH**

| 요인 | 점수 |
|---|---|
| affected_files_points | 24 |
| direct_importers_points | 15 |
| call_sites_points | 12 |
| depth_points | 6 |
| change_scale_points | 4.3 |
| api_break_points | 0 |
| coverage_gap_points | 4 |

## 변경 분석

- 변경 줄 수: 2 / 전체 14
- 문법: 오류 — SyntaxError: '(' was never closed (line 4)
- 시그니처 변경: 없음
- 삭제된 정의: 없음
- 추가된 정의: 없음

### Diff

```diff
--- a/target
+++ b/target
@@ -1,7 +1,7 @@
 """핵심 연산 모듈."""
 
 
-def add(a, b):
+def add(a, b:
     return a + b
 
 
```

## 그림자 실행

- 판정: **FAIL**
- 원본 무결성: 유지됨 (해시 5bae05d9ef3e… → 5bae05d9ef3e…)
- 문법 검사 (code_gate.py): 오류 — File "/tmp/blast-radar-jy5iw0bw/codebase/core.py", line 4
    def add(a, b:
           ^
SyntaxError: '(' was never closed
- 테스트 러너: None, 통과 0, 실패 0
- 오류: 그림자 문법 오류: File "/tmp/blast-radar-jy5iw0bw/codebase/core.py", line 4
    def add(a, b:
           ^
SyntaxError: '(' was never closed
