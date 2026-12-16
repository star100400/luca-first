# 블래스트 레이더 리포트 — shadow

- 검사 시각: 2026-12-16 08:43:52 UTC
- 코드베이스: `/home/hatch/workspace/crew-tools/code/blast-radar/sample_app`

## 스캔 요약

- 파일 6개, 모듈 6개, import 간선 4개, 정의 10개, 호출 지점 13개

## 대상

- 파일: `calc.py` (모듈 `calc`)

## 영향 범위

- 직접 import 파일 (1): `pricing.py`
- 전이 import 파일 (4), 최대 깊이 3
- 영향 파일 전체 (5): `calc.py`, `checkout.py`, `pricing.py`, `tests/test_checkout.py`, `tests/test_pricing.py`
- 관련 테스트 (2): `tests/test_checkout.py`, `tests/test_pricing.py`
- 테스트 커버리지 비율: 1.0

### 호출 지점

- `pricing.py:8` total → `add` (exact)
- `pricing.py:9` total → `apply_discount` (exact)

## 위험 점수

- **44.7/100 — MEDIUM**

| 요인 | 점수 |
|---|---|
| affected_files_points | 20 |
| direct_importers_points | 5 |
| call_sites_points | 4 |
| depth_points | 9 |
| change_scale_points | 6.7 |
| api_break_points | 0 |
| coverage_gap_points | 0 |

## 변경 분석

- 변경 줄 수: 2 / 전체 9
- 문법: 정상
- 시그니처 변경: 없음
- 삭제된 정의: 없음
- 추가된 정의: 없음

### Diff

```diff
--- a/target
+++ b/target
@@ -6,4 +6,4 @@
 
 
 def apply_discount(price, rate):
-    return price * (1 - rate)
+    return price * (1 + rate)
```

## 그림자 실행

- 판정: **FAIL**
- 원본 무결성: 유지됨 (해시 80ff90fea708… → 80ff90fea708…)
- 문법 검사 (code_gate.py): 정상
- 테스트 러너: direct, 통과 0, 실패 2
  - ❌ `tests/test_checkout.py` — 종료 코드 1
    - stderr 끝부분: `(most recent call last):
  File "/tmp/blast-radar-28k68zfg/codebase/tests/test_checkout.py", line 9, in test_checkout
    self.assertEqual(r["amount"], 800)
AssertionError: 1200.0 != 800

----------------------------------------------------------------------
Ran 1 test in 0.001s

FAILED (failures=1)`
  - ❌ `tests/test_pricing.py` — 종료 코드 1
    - stderr 끝부분: `cent call last):
  File "/tmp/blast-radar-28k68zfg/codebase/tests/test_pricing.py", line 11, in test_discount
    self.assertEqual(total([1000], 0.1), 900)
AssertionError: 1100.0 != 900

----------------------------------------------------------------------
Ran 2 tests in 0.001s

FAILED (failures=1)`
- 오류: 그림자 테스트 실패
