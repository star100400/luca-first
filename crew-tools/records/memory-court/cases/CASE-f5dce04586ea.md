# 사건 CASE-f5dce04586ea — feature.identity_lock.status

- 속성: `feature.identity_lock.status` (특화 기능 상태, 종류 status)
- 유형: 값 충돌
- 심각도: 높음
- 상태: 미결
- 지문(fingerprint): `f5dce04586ea`

## 충돌 값

| 값 | 주장 수 | 출처 파일 |
|---|---|---|
| `completed` | 1 | MEMORY.md |
| `in_progress` | 1 | MEMORY.md |

## 증거 (원문 인용)

### 값 `completed`

- 출처: `MEMORY.md:25` (추출기: feature_status_sentence, 원문 표기: `완성`)
> - 특화 기능 2종이 2026-12-16에 완성됐다. 반증 헌터(`~/workspace/crew-tools/info/hunter/`, 복합 검사 10/10, 실제 철회 DOI 판정 확인)와 캐릭터 동일성 잠금(`~/workspace/crew-tools/design/identity-lock/`, 62명 지문 레지스트리, 복합 검사 10/10, 본인 시트 62/62 통과).

### 값 `in_progress`

- 출처: `MEMORY.md:41` (추출기: feature_status_sentence, 원문 표기: `진행 중`)
> - 반증 헌터대를 정보탐색부 산하 특화 부서로 2026-12-16에 신설하고 헌터 3명(카엘 대장·세라 추적·바인 대안 가설)을 영입했다. 크루 총원 65명. 캐릭터 시트는 `~/workspace/party/characters/07-hunters.md`, Notion 페이지 id `438229e1-2e6b-81fb-9ff2-d16d54bf9d88`. 반증 헌터와 캐릭터 동일성 잠금 개발이 진행 중이다.

## 판례

- 적용 가능한 판례 없음.

## 판결

- 아직 판결 없음. 아래 명령으로 판결을 기록하라.

```bash
python3 court.py verdict --case CASE-f5dce04586ea --adopt <채택 값> --reason "<근거>" --action "<행동 변화>"
```
