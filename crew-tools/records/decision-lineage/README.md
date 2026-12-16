# 결정 계보 탐정 (Decision Lineage Detective)

결정을 "왜 그렇게 정했는가"까지 기록하고, 옛 결정이 새 결정으로 대체되는
계보를 추적하며, 재검토 시점이 온 결정을 재투표 안건으로 올리는 도구.
루루 원정대 기록·문서부 보조 프로그램.

## 결정 스키마 (JSON: `data/decisions.json`)

| 필드 | 뜻 |
|---|---|
| `id`, `title`, `date`, `status` | 식별자·제목·결정일·상태(active/superseded) |
| `context` | 맥락 — 왜 이 결정이 필요했는가 (필수) |
| `chosen` | 채택한 선택지 (필수) |
| `options_considered` | 검토한 선택지 목록 |
| `rejected_alternatives` | 탈락 대안 `[{option, reason}]` — 이유 필수, 채택안과 중복 금지 |
| `accepted_downsides` | 수용한 단점 목록 |
| `valid_until` | 유효기간 (YYYY-MM-DD, 없으면 무기한) |
| `revisit_conditions` | 재검토 조건 `[{kind: keyword/date/manual, keyword, description}]` |
| `supersedes` / `superseded_by` | 계보 링크 (양방향 자동 유지) |
| `source {path, quote, line, verified}` | 원문 출처와 인용 검증 결과 |

## 사용법

```bash
cd ~/workspace/crew-tools/records/decision-lineage

# 결정 등록 (탈락 대안·단점·유효기간·재검토 키워드·계보 연결)
python3 lineage.py add --title "정예 요원 7명 체제 운영" \
  --context "체제 전환 이후 고정 부서 해체" --chosen "정예 요원 7명으로만 수행" \
  --rejected "60명 체제 유지::루안 명령으로 전원 해고됨" \
  --downside "동시 병렬 폭 감소" --valid-until 2027-06-30 \
  --revisit-keyword "인력 부족" --supersedes <옛결정ID> \
  --source ~/workspace/party/roster.md --quote "원문 인용..."

# 문서에서 결정 후보 추출 + 인용 검증 (--save 시 저장소 등록)
python3 lineage.py extract --doc ~/MEMORY.md --doc ~/workspace/party/roster.md --save

# 계보 트리 리포트 / 재투표 안건 / 인용 재검증
python3 lineage.py report --as-of 2026-12-16
python3 lineage.py revisit --as-of 2027-07-01 --scan ~/workspace/party/roster.md
python3 lineage.py verify --update

# 기존 도구 연동: mission_record.py 임무 대장의 decisions 가져오기
python3 lineage.py import-missions

# 조회
python3 lineage.py list
python3 lineage.py show <결정ID>
python3 lineage.py link --new <새ID> --old <옛ID>
```

- 추출 규칙: 결정 표지(확정·정해졌·채택·승인·하기로 했다·유지한다 등) 점수 2 이상인 문장만 후보로 삼고, "결정권자" 같은 직함 표현은 제외한다. 후보 인용은 공백 정규화 후 원문에 실제 존재하는지 검증한다.
- 계보 무결성: 자기참조·없는 대상·순환 supersedes는 등록 시 거부하고, 한 결정을 여럿이 대체하는 분기는 리포트에서 문제로 보고한다.
- 재검토: `valid_until`이 기준일보다 이전이면 만료 안건, `keyword` 조건은 `--scan` 문서에서 키워드가 감지되면 안건이 된다. 대체된 결정은 안건에서 제외된다. 유효기간 당일은 아직 유효로 본다.
- 종료 코드: 0=정상, 1=verify 실패, 2=실행 오류.

## 검수

루안 강화 프로토콜(변수 10종 복합 검사)을 `test_composite.py`로 실행한다.

```bash
python3 test_composite.py   # 10/10 통과해야 완료
```

변수: V1 스키마 검증, V2 저장 왕복·중복 거부, V3 추출 정확도, V4 인용 검증,
V5 superseded 체인, V6 무결성 거부(순환 등), V7 계보 리포트, V8 유효기간 재검토,
V9 키워드 재검토, V10 실제 문서(MEMORY.md·roster.md) 통합 + CLI E2E.

## 파일

- `lineage.py` — 본체 CLI
- `test_composite.py` — 복합 검사
- `data/decisions.json` — 결정 저장소
- `output/` — 추출 후보·계보 리포트·재투표 안건
