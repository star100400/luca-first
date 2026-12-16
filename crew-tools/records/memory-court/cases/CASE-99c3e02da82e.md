# 사건 CASE-99c3e02da82e — rules.count

- 속성: `rules.count` (운영 규칙, 종류 number)
- 유형: 값 충돌
- 심각도: 중간
- 상태: 미결
- 지문(fingerprint): `99c3e02da82e`

## 충돌 값

| 값 | 주장 수 | 출처 파일 |
|---|---|---|
| `11` | 1 | workspace/party/roster.md |
| `8` | 1 | MEMORY.md |

## 증거 (원문 인용)

### 값 `11`

- 출처: `workspace/party/roster.md (파생 주장)` (추출기: rules_listed_count, 원문 표기: `번호 목록 11개`)
> (파생) 규칙 섹션 번호 목록 11개

### 값 `8`

- 출처: `MEMORY.md:34` (추출기: rules_stated, 원문 표기: `운영 규칙 8개`)
> - 루루 크루 운영 규칙 8개가 2026-12-16에 확정됐다. 임무는 루카가 배치를 제안하고 루안이 승인한 뒤 실행하며, 부서장 보고 → 루카 검수 → 루안 최종 보고 흐름을 따른다. 규칙 전문은 `~/workspace/party/roster.md`에 있다.

## 판례

- 적용 가능한 판례 없음.

## 판결

- 아직 판결 없음. 아래 명령으로 판결을 기록하라.

```bash
python3 court.py verdict --case CASE-99c3e02da82e --adopt <채택 값> --reason "<근거>" --action "<행동 변화>"
```
