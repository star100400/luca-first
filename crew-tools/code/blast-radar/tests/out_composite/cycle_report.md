# 블래스트 레이더 리포트 — analyze

- 검사 시각: 2026-12-16 08:44:09 UTC
- 코드베이스: `/home/hatch/workspace/crew-tools/code/blast-radar/tests/fixtures/app`

## 스캔 요약

- 파일 15개, 모듈 15개, import 간선 10개, 정의 21개, 호출 지점 19개
- 파싱 오류 파일 (스캔은 계속됨):
  - `broken.py`: SyntaxError: invalid syntax (line 4)

## 대상

- 파일: `cycle_b.py` (모듈 `cycle_b`)

## 영향 범위

- 직접 import 파일 (1): `cycle_a.py`
- 전이 import 파일 (1), 최대 깊이 1
- 영향 파일 전체 (2): `cycle_a.py`, `cycle_b.py`
- 관련 테스트 (0): 없음
- 테스트 커버리지 비율: 0.0

### 호출 지점

- `cycle_a.py:5` fa → `cycle_b.fb` (exact)

## 위험 점수

- **33/100 — MEDIUM**

| 요인 | 점수 |
|---|---|
| affected_files_points | 8 |
| direct_importers_points | 5 |
| call_sites_points | 2 |
| depth_points | 3 |
| change_scale_points | 0 |
| api_break_points | 0 |
| coverage_gap_points | 15 |
