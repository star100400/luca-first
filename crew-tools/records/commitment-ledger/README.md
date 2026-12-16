# 약속 채권 원장 (Commitment Ledger)

문서·기록 속 약속을 채권처럼 원장에 올리고, 증거로 이행 여부를 판정하고,
기한 단계별로 리마인드하는 기록·문서부 도구.

## 사용법

```bash
# 1) 스캔: 문서에서 약속 후보를 뽑아 원장(SQLite+JSON)에 등록
python3 ledger.py scan ~/MEMORY.md ~/workspace/party/roster.md ~/workspace/crew-tools/ops/data/agenda.json

# 2) 판정: 증거(임무 대장·증거 파일·안건 상태)로 이행/미이행/판정불가
python3 ledger.py judge --evidence ~/workspace/crew-tools/records/output

# 3) 리마인드: 초과/D-Day/D-1/D-3 이내/예정/기한 미정 + 확인 질문
python3 ledger.py remind

# 목록
python3 ledger.py list
```

모든 명령에 `--today YYYY-MM-DD`로 기준일을 고정할 수 있다(테스트·재현용).

## 동작 원리

- **스캔**: "하기로 했다", "대기 중", "기다리는 중", "약속", 기한 표현 등을 탐지해
  채무자·기한·확신 등급(높음/중간/낮음)·원문 인용·출처(파일:행)로 구조화한다.
  - 확신 점수: 강한 표현 +3, 명시 채무자 +2, 명시 기한 +2, 중간 표현 +1, 완충 표현(제안·검토·가능하면) -2.
    합계 ≥5 높음, 3~4 중간, ≤2 낮음.
  - 날짜는 "까지/마감/기한" 문맥이 있을 때만 기한으로 본다("2026-12-16 기준" 같은 기준일은 오인하지 않음).
    무효 날짜(2026-13-40)는 거부하고 신호에 기록한다. 내일/모레/다음 주는 근사 기한으로 변환한다.
  - "하지 않기로" 같은 부정 약속은 `cancelled`로 남기고 리마인드에서 제외한다.
  - "완성했다" 같은 과거 완료문은 등록하지 않는다. 같은 인용은 해시 ID로 중복 병합한다.
  - agenda.json의 `items`는 owner→채무자, due→기한, status=done→이행 증거로 연동한다.
- **판정**: 인용문 속 파일 경로 실존, 증거 문서 핵심 토큰 3개 이상 겹침,
  `mission_record.py` 임무 대장(missions.jsonl)의 초안 실존을 증거로 본다.
  증거 있음→이행, 기한 경과+증거 없음→미이행, 그 외(기한 미도래·미정·낮은 확신·취소)→판정불가.
- **리마인드**: 초과 / D-Day / D-1 / D-3 이내 / 예정(3일 초과) / 기한 미정 단계로 나눈다.
  낮은 확신 등급은 리마인드가 아니라 **확인 질문 목록**으로 분리한다.

## 산출물

- `data/ledger.db` (SQLite), `data/ledger.json` — 원장
- `output/reminders.md`, `output/reminders.json` — 리마인드 리포트

## 검수

```bash
python3 test_composite.py   # 변수 10종 복합 검사 (하나라도 놓치면 전체 재검사)
```

종료 코드: 0=정상, 1=초과 미이행 발견(judge/remind), 2=실행 오류.
