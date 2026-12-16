# 블래스트 레이더 (Blast Radar)

루루 크루 코드 작성부 특화 기능. 코드를 바꾸기 전에 **영향 범위(블래스트 반경)**를
예측하고, **그림자 실행**으로 변경이 테스트를 깨지 않는지 원본을 건드리지 않고 확인한다.

## 무엇을 하나

1. **스캔** — Python 코드베이스를 `ast`로 파싱해 import 그래프와 함수/클래스
   정의·호출(참조) 그래프를 구축한다. 상대 import, `from x import y as z` 별칭,
   모듈 속성 호출(`mod.func()`), 메서드 호출(`obj.method()`, `self.method()`)을 해석한다.
2. **영향 분석** — 특정 파일/함수를 바꾸면 어디까지 번지는지 역방향 의존성으로 계산한다.
   - 직접/전이 import 파일 (순환 import 안전)
   - 대상 함수를 호출하는 지점 (확정 / 이름 후보 다수인 "가능성" 구분)
   - 관련 테스트 선별 (영향권과 전이 import가 겹치는 테스트만)
   - **위험 점수 0~100** (LOW <30, MEDIUM <55, HIGH <80, CRITICAL ≥80)
3. **그림자 실행** — 코드베이스를 임시 디렉터리에 복사해 변경을 적용하고,
   관련 테스트만 실행한다. 원본 파일은 SHA-256 해시로 전후 무결성을 검증한다.
   관련 테스트가 없으면 대상 모듈 스모크 import로 대체한다.
4. **리포트** — 영향 범위, 위험 점수 요인표, 그림자 실행 결과, unified diff를
   Markdown + JSON으로 출력한다.

### 위험 점수 요인

| 요인 | 배점 | 기준 |
|---|---|---|
| 영향 파일 수 | 최대 30 | 영향 파일 × 4 |
| 직접 import 수 | 최대 20 | 직접 import 파일 × 5 |
| 호출 지점 수 | 최대 15 | 호출 지점 × 2 |
| 전이 깊이 | 최대 10 | 최대 깊이 × 3 |
| 변경 규모 | 최대 15 | 변경 줄 비율 × 30 |
| 테스트 커버리지 공백 | 최대 15 | 관련 테스트 없음 15 / 커버리지 <50% 8 / <100% 4 |
| API 파괴 | 15~35 | 시그니처 변경 +15, 정의 삭제 +20 |

### 기존 도구 연동

같은 부서의 `../code_gate.py`가 있으면 그림자 사본의 변경 파일 문법 검사를
그 게이트로 수행하고 결과를 리포트에 포함한다 (`via: code_gate.py`).
없으면 `py_compile`로 대체한다.

## 사용법

```bash
cd ~/workspace/crew-tools/code/blast-radar

# 그래프 구축 및 요약
python3 blast_radar.py scan --root ./myapp

# 파일 단위 영향 분석
python3 blast_radar.py analyze --root ./myapp --target core.py

# 함수 단위 영향 분석 (메서드는 Class.method 형태)
python3 blast_radar.py analyze --root ./myapp --target core.py --function Engine.ignite

# 변경안을 반영한 위험 점수까지 계산
python3 blast_radar.py analyze --root ./myapp --target core.py --change-file new_core.py

# 그림자 실행: 변경 파일 / 문자열 교체 / 패치 중 하나
python3 blast_radar.py shadow --root ./myapp --target core.py --change-file new_core.py
python3 blast_radar.py shadow --root ./myapp --target core.py --replace "return a + b" "return a - b"
python3 blast_radar.py shadow --root ./myapp --target core.py --patch-file fix.patch

# 위험 등급이 HIGH 이상이면 실패로 취급 (CI 게이트용)
python3 blast_radar.py analyze --root ./myapp --target core.py --fail-on-risk HIGH
```

종료 코드: `0` 정상(그림자 통과 포함), `1` 그림자 실행 실패 또는 `--fail-on-risk` 도달,
`2` 사용법/대상 오류(없는 파일·함수, 교체 문자열 없음).

리포트는 `--report` 경로(기본 `blast_radar_report.md`)에 Markdown과 JSON으로 함께 생성된다.

테스트 러너: `pytest`가 설치돼 있으면 `pytest -q`로 관련 테스트를 실행하고,
없으면 각 테스트 파일을 직접 실행한다(`unittest.main()` / assert 스크립트 모두 동작).
직접 실행 시 테스트 파일의 조상 디렉터리들을 `PYTHONPATH`에 넣어 중첩 앱 구조에서도
import가 되게 한다.

## 검수 (강화 프로토콜)

```bash
python3 test_composite.py
```

테스트 변수 10종(B1~B10)을 하나의 복합 문제로 검증한다. 하나라도 놓치면 불가이며,
기능을 강화한 뒤 전체를 다시 검사한다.

| 변수 | 내용 |
|---|---|
| B1 | import 그래프 정확성 (직접 import 역방향 탐지) |
| B2 | 전이 의존성 (깊이 2 전파) |
| B3 | 함수 호출 지점 탐지 (별칭 + 모듈 속성 + 메서드 호출) |
| B4 | 순환 import 안전성 |
| B5 | 문법 오류 파일 내성 (스캔 계속 + 오류 기록) |
| B6 | 위험 점수 변별 (허브 > 리프, 시그니처 변경·커버리지 공백 가중) |
| B7 | 그림자 실행 정상 변경 통과 (원본 해시 불변) |
| B8 | 그림자 실행 파괴 변경 탐지 (원본 해시 불변) |
| B9 | 그림자 문법 파괴 탐지 (code_gate 연동) |
| B10 | 리포트 완전성 + 관련 테스트 선별 + 오류 처리 (종료 코드 2) |

## 실전 실행 예시 (이 디렉터리에 포함)

- `sample_app/` — calc → pricing → checkout 체인의 샘플 앱.
  `out/sample_shadow_ok.md`(동작 보존 변경 PASS),
  `out/sample_shadow_break.md`(할인 로직 파괴 FAIL 탐지) 참고.
- 실제 crew-tools 코드 적용: `out/crewtools_codegate_analyze.md`,
  `out/crewtools_codegate_shadow.md`, `out/self_analyze.md`(자기 적용).

## 한계

- 정적 분석이다. `subprocess`로 다른 스크립트를 실행하는 관계(예:
  `test_composite.py` → `code_gate.py`)나 동적 import(`importlib`, `__import__`),
  `getattr` 경유 호출은 그래프에 잡히지 않는다. 관련 테스트 선별도 정적 import 기준이다.
- 메서드 호출은 이름 기반 후보 탐색을 병행한다. 같은 이름의 메서드가 여럿이면
  "가능성 있는 호출 지점"으로 분리해 보고한다.
- `--root`는 앱 단위로 잡는 것이 좋다. 여러 앱이 섞인 상위 디렉터리를 루트로 잡으면
  중첩 앱 내부 import가 모듈명으로 해석되지 않을 수 있다 (그림자 테스트 실행은
  조상 디렉터리 `PYTHONPATH` 보정으로 동작한다).
- 그림자 실행은 파일 복사 기반이라 네트워크·DB 등 외부 상태에 의존하는 테스트는
  그대로 실행되며, 그 부수효과까지 격리하지는 않는다.

## 파일 구성

| 파일 | 설명 |
|---|---|
| `blast_radar.py` | 본체 CLI (scan / analyze / shadow) |
| `test_composite.py` | 강화 검수 프로토콜 (변수 10종) |
| `sample_app/` | 실전 실행용 샘플 코드베이스 |
| `tests/fixtures/` | 복합 검수 픽스처 (실행 시 생성) |
| `tests/out_composite/` | 복합 검수 산출물 (리포트·summary.json) |
| `out/` | 실전 실행 리포트 |
