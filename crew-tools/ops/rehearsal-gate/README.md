# 임무 리허설 게이트 (rehearsal-gate)

실제 임무 실행 전에 임무 정의를 격리 샌드박스에서 드라이런으로 리허설하는 특화 기능.
원본 파일은 건드리지 않으며, 실행 전후 해시 비교로 무결성을 검증한다.

## 사용법

```bash
python3 rehearsal_gate.py sample --out /tmp/demo          # 샘플 임무 생성
python3 rehearsal_gate.py validate /tmp/demo/mission.json # 임무 정의 검증
python3 rehearsal_gate.py premortem /tmp/demo/mission.json # 프리모템 체크리스트
python3 rehearsal_gate.py run /tmp/demo/mission.json \
  --perturb missing_input --perturb network_offline \
  --out report.json --harness harness.md                  # 드라이런 + 교란 주입
python3 rehearsal_gate.py harness /tmp/demo/mission.json --out harness.md
python3 test_composite.py                                  # 강화 검수 (복합 10변수)
```

종료 코드: `0`=리허설 통과, `1`=실패/검증 실패, `2`=사용법 오류.

## 임무 정의 (JSON)

```json
{
  "name": "임무 이름",
  "type": "code",
  "inputs": ["input.txt"],
  "steps": [
    {"id": "s1", "action": "read", "path": "input.txt", "expect_contains": "키워드"},
    {"id": "s2", "action": "copy", "src": "input.txt", "dst": "copied.txt"},
    {"id": "s3", "action": "run", "command": ["python3", "transform.py"], "produces": ["result.txt"]},
    {"id": "s4", "action": "assert_exists", "path": "result.txt"}
  ]
}
```

- `type`: `mission_gate.py`의 임무 유형(image/code/records/info/music/ops). 지정 시 프리모템에 해당 유형 검수 항목이 병합된다.
- 단계 action: `read` / `write` / `append` / `copy` / `mkdir` / `delete` / `run` / `http_get` / `assert_exists`
- `critical`(기본 true): 실패 시 후속 단계 중단(skipped). false면 계속 진행.
- 모든 경로는 샌드박스 상대 경로. `../` 탈출은 차단된다.
- `run`의 command는 argv 리스트. `{sandbox}` 치환 지원, `REHEARSAL_SANDBOX` 환경 변수 제공.

## 교란 시나리오

| 교란 | 주입 방식 | 기대 거동 |
|---|---|---|
| `missing_input[:경로]` | 샌드박스에서 입력 삭제 | 첫 참조 단계 실패 + 후속 skipped |
| `readonly[:경로]` | 출력 경로 읽기 전용화 | 쓰기 단계 오류 기록 |
| `network_offline` | http_get 강제 실패 + 무효 프록시 env | 네트워크 단계 실패 기록 |
| `corrupt_input[:경로]` | 입력 바이트 손상 | 파싱/기대값 검사에서 실패 |
| `empty_input[:경로]` | 입력 비움 | 기대값 검사에서 실패 |

## 판정

- **PASS**: 베이스 드라이런 전 단계 통과 + 원본 무결성 유지.
- 교란 실행은 "우아한 실패"(하네스가 죽지 않고 실패가 기록·전파됨) 여부를 별도 보고한다.

## 산출물

- JSON 리포트: 실행별 단계 결과, 산출물 해시 목록, 원본 해시, 프리모템, 판정
- 하네스 마크다운: 단계 체크리스트, 중단 조건, 복구 절차, 프리모템, 교란 시나리오, 결과 요약

## 연동

- `../mission_gate.py`의 유형별 체크리스트를 프리모템에 재사용한다 (읽기 전용, 기존 파일 미변경).
- 리허설 PASS 후 실제 실행 → mission_gate 검수 게이트로 최종 보고하는 흐름을 권장한다.
