# 면역 아레나 (Immune Arena)

고장 난 Python 스크립트를 자동으로 치료하는 규칙 기반 자가 치유 도구다.
실패를 수집해 패치 후보들을 샌드박스에서 경쟁시키고, 통과한 가장 작은
변경만 백업 후 승격한다. 승격된 패치는 항체 DB에 저장되어 같은 패턴이
재발하면 즉시 재적용된다.

## 사용법

```bash
# 기본 치료
python3 immune_arena.py heal broken.py

# 실행 디렉터리와 관련 테스트 지정, JSON 리포트 저장
python3 immune_arena.py heal broken.py --cwd /elsewhere --test test_broken.py --report heal.json

# 아레나만 돌리고 승격하지 않기
python3 immune_arena.py heal broken.py --dry-run

# 항체 DB 조회
python3 immune_arena.py antibodies
python3 immune_arena.py show "NameError:json"
```

한 줄 요약: `python3 immune_arena.py heal <스크립트>` 한 번이면 실패 수집부터
패치 경쟁·백업·승격·항체 저장까지 끝난다.

### 주요 옵션

| 옵션 | 설명 |
| --- | --- |
| `--args "..."` | 대상 스크립트에 넘길 인자 |
| `--cwd DIR` | 실행 작업 디렉터리 (기본: 현재 디렉터리) |
| `--test TEST` | 관련 테스트 스크립트. 대상 경로를 인자로 받으며 종료 코드 0이어야 후보 통과 |
| `--db PATH` | 항체 DB JSON 경로 (기본: 도구 폴더의 `antibody_db.json`) |
| `--timeout SEC` | 실행 타임아웃 (기본 15초) |
| `--expect-exit N` | 기대 종료 코드 (기본 0) |
| `--dry-run` | 승격 없이 아레나 결과만 확인 |
| `--backup-dir DIR` | 백업 디렉터리 (기본: 스크립트 디렉터리) |
| `--no-code-gate` | code_gate 승격 전 검사 생략 |
| `--report PATH` | JSON 리포트 경로 |

종료 코드: `0`=치유 완료/정상, `1`=치유 실패, `2`=사용법 오류,
`3`=승격 차단(백업 실패 또는 code_gate 실패).

## 동작 흐름

1. **실패 수집** — 대상 스크립트를 서브프로세스로 실행해 종료 코드와
   stderr 트레이스백을 수집하고, 오류 유형(예: `NameError`,
   `FileNotFoundError`, `UnicodeDecodeError`)과 분류(name/import/
   file-not-found/permission/encoding/syntax 등), 실패 줄 번호,
   오류 서명(예: `NameError:json`)을 만든다.
2. **항체 빠른 경로** — 항체 DB에 같은 서명이 있으면 저장된 규칙·파라미터로
   패치를 재생성해 샌드박스에서 검증하고 바로 승격한다.
3. **아레나 경쟁** — 항체가 없거나 검증에 실패하면 규칙 기반 패치 후보를
   모두 생성한다. 각 후보를 스크립트 디렉터리의 샌드박스 복사본에 적용해
   대상 스크립트와 관련 테스트를 실행한다. 통과한 후보만 승격 후보가
   되며, 여러 후보가 통과하면 변경 줄 수·문자 수가 가장 작은 후보를 고른다.
4. **승격 전 검사** — 승격 후보는 `../code_gate.py` 문법 게이트를 통과해야 한다.
5. **백업 필수 승격** — 원본을 `<이름>.bak.<타임스탬프>`로 보존하고 검증한
   뒤에만 패치를 원자적으로 적용한다. 백업에 실패하면 승격이 차단되고
   원본은 그대로 남는다.
6. **승격 후 재검증** — 승격된 원본을 다시 실행해 치유를 확인한다.
   실패하면 백업으로 자동 롤백한다.
7. **항체 저장** — 승격된 패치(규칙, 파라미터, diff)를 오류 서명 키로
   항체 DB JSON에 저장한다.

## 패치 규칙 (7종)

| 규칙 | 대상 오류 | 패치 |
| --- | --- | --- |
| R1 missing-import | `NameError`, `ImportError` | 누락 import 추가 / 모듈 탐색 경로 보정 |
| R2 relative-path-anchor | `FileNotFoundError` | 상대 경로 리터럴을 `Path(__file__).parent` 기준으로 고정 |
| R3 encoding-fix | `UnicodeDecodeError` 등 | `open()`/`read_text()`에 cp949·utf-8·utf-8-sig 인코딩 후보 적용 |
| R4 missing-file-create | `FileNotFoundError` | 없는 데이터 파일을 확장자별 기본값으로 생성하는 가드 삽입 |
| R5 permission-fix | `PermissionError` | 실패 지점 앞에서 chmod로 권한 복구 |
| R6 missing-dir-create | `FileNotFoundError` | 실패 지점 앞에서 출력 디렉터리 `mkdir(parents=True)` |
| R7 syntax-fix | `SyntaxError` | 누락된 콜론 추가 / 닫는 괄호 보정 |

규칙은 후보만 만들 뿐, 승격 여부는 아레나 실행 결과가 결정한다.
예를 들어 상대 경로 오류에서는 R2(경로 고정)와 R4(빈 파일 생성)가 함께
경쟁하고, 파일 내용이 맞아야 하는 스크립트에서는 R4가 탈락한다.

## 항체 DB

기본 경로는 도구 폴더의 `antibody_db.json`이다. 서명을 키로 규칙 ID,
파라미터, diff, 승격 시각, 적중 횟수를 저장한다. 재적용 시에는 저장된
규칙·파라미터로 현재 소스에 맞는 패치를 재생성하므로, 파일이 달라도
같은 오류 패턴이면 치료할 수 있다.

## 검수

```bash
python3 test_composite.py
```

강화 검수 프로토콜: 테스트 변수 10가지(V1 누락 import, V2 상대 경로,
V3 인코딩, V4 없는 파일, V5 없는 디렉터리, V6 권한, V7 문법,
V8 최소 변경 우선, V9 항체 재적용, V10 안전장치)를 하나의 복합 문제로
한 번에 전부 검증한다. 하나라도 놓치면 불가이며, 강화 후 전체를 다시
검사한다. 산출물은 `tests/out_composite/`에 남는다.

## 파일 구성

- `immune_arena.py` — 본체 CLI
- `test_composite.py` — 복합 검수 (변수 10종)
- `antibody_db.json` — 항체 DB (실행 시 생성)
- `tests/out_composite/` — 검수 산출물 (샘플 스크립트, 리포트, 요약)
