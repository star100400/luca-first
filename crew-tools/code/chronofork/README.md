# 크로노포크 (Chronofork)

다단계 스크립트/파이프라인 실행을 단계별 **스팬(span)** 으로 기록하고, 과거 스팬 지점에서 **분기(fork)** 해 이후 단계만 재실행하며, 원본과 포크의 산출물을 해시/diff로 비교하는 도구다.

"파이프라인 3단계가 잘못됐는데 1~2단계는 30분 걸린다" 같은 상황에서, 처음부터 다시 돌리지 않고 2단계 종료 시점의 작업 디렉터리 상태로 되돌아가 3단계부터만 다시 실행할 수 있다. 원본 실행 기록은 그대로 보존되므로 "원본 vs 수정본" 산출물 비교도 가능하다.

## 핵심 개념

| 개념 | 설명 |
|---|---|
| 스팬(span) | 파이프라인 한 단계의 실행 기록. `span_id`, 시작/종료 시각, 명령, 입력(해시 포함), 출력, 종료 코드, 상태, `side_effect` 플래그를 담는다 |
| 스냅샷 | 각 스팬 종료 시점의 작업 디렉터리 복사본 + 파일별 SHA-256 해시 목록(manifest). 스토어의 `runs/<run_id>/snapshots/<span_id>/` 에 저장 |
| 포크 | 지정 스팬의 스냅샷으로 작업 디렉터리를 복원한 뒤 **이후 단계만** 재실행. 접두 스팬은 `inherited` 로 상속 표시. 원본 기록은 변경하지 않는다 |
| side_effect 스팬 | 네트워크 호출·외부 전송 등 외부 부작용이 있는 단계. 포크 재실행에서 **제외**되고 `skipped_side_effect` 로 기록되며 비교 리포트에 명시된다 |
| 비교 | 두 실행의 스팬별 스냅샷 해시와 최종 산출물을 비교해 추가/삭제/변경/동일 + 텍스트 unified diff 리포트(Markdown + JSON)를 낸다 |

## 사용법

```bash
# 1) 기록하며 실행
python3 chronofork.py run --pipeline pipeline.json --workdir ./work --store ./store

# 2) 중간 스팬에서 포크 (이후 단계만 재실행, 파이프라인 교체 가능)
python3 chronofork.py fork --store ./store --run <RUN_ID> --from-span s002-transform \
    --workdir ./work-fork --pipeline pipeline_v2.json

# 3) 원본 vs 포크 비교
python3 chronofork.py compare --store ./store --a <RUN_ID> --b <FORK_ID> --report compare.md

# 목록·상세
python3 chronofork.py list --store ./store
python3 chronofork.py show --store ./store --run <RUN_ID>
```

한 줄 요약: `run` 으로 기록하고, `fork --from-span <스팬>` 으로 분기해 이후 단계만 다시 돌리고, `compare` 로 산출물 차이를 확인한다.

### 포크 옵션

- `--from-span <span_id|step_id>`: 이 스팬 **이후** 단계를 재실행한다 (기본 동작).
- `--include-span`: 포크 스팬 자체부터 재실행한다. 직전 스팬 스냅샷으로 복원한다 (첫 스팬이면 빈 작업 디렉터리에서 시작).
- `--pipeline <json>`: 재실행에 쓸 교체 파이프라인. 생략하면 원본 파이프라인을 재사용한다. 단계 id·순서는 원본과 같은 인덱스 체계를 유지하는 것이 좋다.
- `--workdir`: 포크 작업 디렉터리. 생략하면 원본 작업 디렉터리 옆에 `<이름>-fork-<run_id>` 로 자동 생성한다.
- `--git-worktree`: 작업 디렉터리가 git 저장소면 `git worktree add` 를 시도한다. 실패하거나 git 저장소가 아니면 스냅샷 복원으로 폴백하고 그 사실을 기록에 남긴다. (산출물 파일 상태는 어느 경우든 스냅샷이 기준이다.)
- `--continue-on-failure`: 단계가 실패해도 다음 단계를 계속 실행한다. 기본값은 실패 시 중단.

## 파이프라인 정의 (JSON)

```json
{
  "name": "sample-pipeline",
  "steps": [
    {"id": "prepare", "name": "입력 준비",
     "command": ["python3", "-c", "open('input.txt','w').write('hello\\n')"],
     "inputs": [], "outputs": ["input.txt"], "side_effect": false},
    {"id": "notify", "name": "외부 알림",
     "command": "curl -s https://example.com/hook",
     "inputs": ["result.txt"], "outputs": [], "side_effect": true}
  ]
}
```

- `id` (필수, 중복 불가), `command` (필수): 문자열이면 셸로, 리스트면 셸 없이 실행한다. 작업 디렉터리가 cwd다.
- `inputs` / `outputs`: 작업 디렉터리 기준 상대 경로. inputs는 실행 전 해시를, outputs는 실행 후 존재 여부·해시를 기록한다. 선언하지 않은 변경 파일도 스냅샷 diff로 `discovered_outputs` 에 자동 기록된다.
- `env`: 단계별 추가 환경 변수.
- `side_effect`: `true` 면 외부 부작용 단계로 표시되어 포크 재실행에서 제외된다. **실제로 외부에 영향을 주는 단계(네트워크, 메일 발송, 외부 API 쓰기)는 반드시 표시할 것.** 표시하지 않으면 포크에서 그대로 다시 실행된다.

샘플: [`examples/pipeline.json`](examples/pipeline.json)

## 스토어 구조

```
<store>/
  runs/
    <run_id>/
      run.json                  # 실행 전체 기록 (파이프라인, 스팬 목록, 계보)
      snapshots/
        s001-prepare/
          manifest.json         # 파일 해시 목록 + manifest_hash
          files/                # 작업 디렉터리 복사본
        s002-transform/
          ...
```

- 스냅샷은 `__pycache__` 와 스토어 자체(스토어가 작업 디렉터리 안에 있는 경우)를 제외하고 작업 디렉터리 전체를 복사한다.
- 포크 실행의 `run.json` 에는 `parent_run_id`, `fork_from_span`, 복원 정보(`restore.restore_ok`, 복원 해시)가 남는다.
- 비교 리포트는 Markdown과 같은 이름의 JSON으로 함께 생성된다.

## 비교 리포트 읽는 법

- **최종 산출물 비교**: 각 실행의 마지막 스팬 스냅샷을 해시로 비교한다. 추가(B에만 있음)/삭제(A에만 있음)/변경(해시 다름)/동일.
- **변경 파일 diff**: 텍스트 파일(64KB 이하, UTF-8)이면 unified diff를 첨부한다. 바이너리·대용량은 해시 차이만 표시한다.
- **스팬별 비교**: 단계마다 상태·종료 코드·스냅샷 동일 여부를 표로 보여준다. 어느 단계부터 갈라졌는지 한눈에 보인다.
- **side_effect 비고**: 포크에서 제외된 스팬 목록과, 그 부작용이 재현되지 않았다는 사실을 명시한다. side_effect 단계가 만들던 파일이 포크에 없으면 "삭제됨"으로 나타나는 것이 정상이다.
- `--fail-on-diff` 를 주면 산출물이 다를 때 종료 코드 1을 반환한다 (CI 게이트용).

## 종료 코드

| 명령 | 0 | 1 | 2 |
|---|---|---|---|
| `run` / `fork` | 전 단계 성공 | 단계 실패 | 사용법·파일 오류 |
| `compare` | 비교 완료 (차이 있어도 0) | `--fail-on-diff` 이고 차이 있음 | 사용법·파일 오류 |

## 주의·한계

- 스냅샷은 파일 상태만 복원한다. 프로세스 메모리, 열린 소켓, DB 상태 같은 실행 중 상태는 복원 대상이 아니다.
- 단계가 작업 디렉터리 **밖**에 쓰는 파일은 스냅샷에 잡히지 않는다. 산출물은 작업 디렉터리 안에 두는 것을 권장한다.
- 타임스탬프처럼 실행마다 달라지는 내용을 파일에 쓰면 비교에서 항상 "변경됨"으로 나타난다. 결정적(deterministic) 산출물을 권장한다.
- 스토어 용량은 스냅샷 수 × 작업 디렉터리 크기에 비례한다. 큰 산출물이 많으면 주기적으로 오래된 실행을 정리할 것.

## 검수

강화 검수 프로토콜에 따라 변수 10종을 하나의 복합 시나리오로 검증한다.

```bash
python3 test_composite.py   # 10/10 통과 시 종료 코드 0
```

검증 변수: V1 스팬 기록 완전성, V2 스냅샷 해시·복사본 정확성, V3 스냅샷 복원 충실도, V4 원본 기록 보존, V5 이후 단계만 재실행, V6 side_effect 제외·명시, V7 변경 파일·diff 탐지, V8 추가/삭제 탐지, V9 실패 스팬 중단, V10 계보·시각 무결성.

## 파일

- `chronofork.py` — 본체 CLI (표준 라이브러리만 사용)
- `test_composite.py` — 복합 검사 (변수 10종)
- `examples/pipeline.json` — 샘플 파이프라인
