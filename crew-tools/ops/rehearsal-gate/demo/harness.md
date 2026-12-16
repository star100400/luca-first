# 실행 하네스 — 샘플 임무: 입력 복사·변환·검증

> 임무 리허설 게이트 생성 | 2026-12-16T17:41:43+09:00 | 유형: code

## 1. 단계 체크리스트

- [ ] 1. `s1_read` (read, critical) — 리허설: passed
  - 입력 읽기
- [ ] 2. `s2_copy` (copy, critical) — 리허설: passed
  - 입력 복사
- [ ] 3. `s3_run` (run, critical) — 리허설: passed
  - 변환 스크립트 실행
- [ ] 4. `s4_assert` (assert_exists, critical) — 리허설: passed
  - 산출물 확인
- [ ] 5. `s5_write` (write, critical) — 리허설: passed
  - 요약 작성

## 2. 중단 조건 (Abort Conditions)

- critical 단계가 하나라도 실패하면 즉시 중단하고 후속 단계를 실행하지 않는다.
- 원본 입력 해시가 실행 전후로 달라지면 즉시 중단하고 원본 오염으로 보고한다.
- 단계가 샌드박스/작업 범위 밖 경로를 건드리려 하면 차단하고 중단한다.
- 기대 산출물(assert_exists/produces)이 없으면 다음 단계로 넘어가지 않는다.
- run 단계가 타임아웃을 초과하면 프로세스를 종료하고 중단한다.

## 3. 복구 절차 (Recovery)

1. 실패 단계의 오류 기록(detail)과 산출물 목록을 확인한다.
2. 입력 누락이면 입력 경로·배포 상태를 복구하고 처음부터 재실행한다 (부분 재실행 금지).
3. 권한 실패면 출력 경로 권한을 복구한 뒤 재실행한다.
4. 네트워크 실패면 재시도 정책(횟수·간격)을 적용하고, 계속 실패하면 오프라인 대체 경로로 전환한다.
5. 부분 산출물은 격리 디렉터리로 옮기거나 삭제한 뒤 재실행해 상태를 오염시키지 않는다.
6. 복구 후 리허설 게이트를 다시 통과해야 실제 실행을 재개한다.

## 4. 프리모템 체크리스트

| 범위 | 실패 가설 | 사전 점검 | 심각도 |
|---|---|---|---|
| 공통 | 입력 파일 누락/경로 변경으로 첫 단계부터 실패 | 모든 입력 파일 존재를 실행 직전 assert로 확인한다 | high |
| 공통 | 실행 중 원본 파일이 오염·훼손된다 | 원본 해시를 실행 전후 비교하고 작업은 복사본에서만 한다 | high |
| 공통 | 중간 실패 후 부분 산출물이 남아 상태를 오염시킨다 | 실패 시 중단·롤백 절차를 하네스에 명시한다 | medium |
| 단계 s1_read (read) | 입력 파일이 없거나 경로가 바뀌었다 | 입력 파일 존재·경로를 실행 직전 확인한다 | high |
| 단계 s1_read (read) | 파일 인코딩/형식이 기대와 다르다 | 샘플 입력으로 파싱을 미리 확인한다 | high |
| 단계 s2_copy (copy) | 복사 원본이 없거나 대상이 이미 있다 | 원본 존재와 대상 충돌 정책을 확인한다 | high |
| 단계 s3_run (run) | 스크립트가 실패하거나 타임아웃난다 | 종료 코드·타임아웃·재시도 정책을 정한다 | high |
| 단계 s3_run (run) | 스크립트가 샌드박스 밖을 건드린다 | 작업 디렉터리와 상대 경로 사용을 강제한다 | high |
| 단계 s4_assert (assert_exists) | 선행 단계 산출물이 생성되지 않았다 | 선행 단계 성공을 먼저 게이트로 확인한다 | high |
| 단계 s5_write (write) | 출력 경로에 쓰기 권한이 없다 | 출력 디렉터리 쓰기 권한을 확인한다 | high |
| 단계 s5_write (write) | 기존 파일을 덮어써 원본을 잃는다 | 덮어쓰기 전 백업/버전 규칙을 정한다 | high |
| 임무 유형 게이트(code) | 검수 항목 미충족: 설계 검토 완료 | 설계 검토 담당의 검토를 거쳤다 | medium |
| 임무 유형 게이트(code) | 검수 항목 미충족: 실제 실행 테스트 | 프로그램을 실제로 실행해 동작을 확인했다 | medium |
| 임무 유형 게이트(code) | 검수 항목 미충족: 출력 결과 검증 | 테스트 입력에 대한 출력이 기대와 일치한다 | medium |
| 임무 유형 게이트(code) | 검수 항목 미충족: 에러 처리·종료 코드 확인 | 실패 경로와 종료 코드(0/1) 의미가 명확하다 | medium |
| 임무 유형 게이트(code) | 검수 항목 미충족: README 사용법 작성 | 실행 명령 예시와 입력/출력 형식이 문서화됐다 | medium |
| 임무 유형 게이트(code) | 검수 항목 미충족: 루카 최종 검수 | 부대장 루카의 최종 검수를 통과했다 | medium |

## 5. 교란 시나리오

- `missing_input`: 입력 파일 삭제 → 첫 참조 단계에서 명확히 실패해야 한다.
- `readonly`: 출력 경로 읽기 전용 → 쓰기 단계가 오류를 기록하고 중단해야 한다.
- `network_offline`: 네트워크 단절 모의 → http_get/run 네트워크 호출이 실패로 기록돼야 한다.
- `corrupt_input` / `empty_input`: 입력 손상·빈 입력 → 파싱/기대값 검사가 잡아내야 한다.

## 6. 리허설 결과 요약

- 판정: **PASS** | 원본 무결성: 유지 | 교란 우아한 실패: 예

### 실행: base
- `s1_read`: passed — 21자 읽음
- `s2_copy`: passed — 
- `s3_run`: passed — exit=0 stdout='transform done' stderr=''
- `s4_assert`: passed — 존재 확인
- `s5_write`: passed — 26바이트 기록

### 실행: perturb:missing_input
- `s1_read`: failed — MissionError: 파일 없음: input.txt
- `s2_copy`: skipped — 선행 critical 단계 실패로 중단
- `s3_run`: skipped — 선행 critical 단계 실패로 중단
- `s4_assert`: skipped — 선행 critical 단계 실패로 중단
- `s5_write`: skipped — 선행 critical 단계 실패로 중단

### 실행: perturb:readonly
- `s1_read`: passed — 21자 읽음
- `s2_copy`: failed — PermissionError: 읽기 전용 경로에 쓰기 시도: rehearsal-bm2ko4sg (권한 실패 모의)
- `s3_run`: skipped — 선행 critical 단계 실패로 중단
- `s4_assert`: skipped — 선행 critical 단계 실패로 중단
- `s5_write`: skipped — 선행 critical 단계 실패로 중단

### 실행: perturb:network_offline
- `s1_read`: passed — 21자 읽음
- `s2_copy`: passed — 
- `s3_run`: passed — exit=0 stdout='transform done' stderr=''
- `s4_assert`: passed — 존재 확인
- `s5_write`: passed — 26바이트 기록

### 실행: perturb:corrupt_input
- `s1_read`: failed — UnicodeDecodeError: 'utf-8' codec can't decode byte 0xff in position 0: invalid start byte
- `s2_copy`: skipped — 선행 critical 단계 실패로 중단
- `s3_run`: skipped — 선행 critical 단계 실패로 중단
- `s4_assert`: skipped — 선행 critical 단계 실패로 중단
- `s5_write`: skipped — 선행 critical 단계 실패로 중단

### 실행: perturb:empty_input
- `s1_read`: failed — MissionError: 기대 문자열 없음: '리허설'
- `s2_copy`: skipped — 선행 critical 단계 실패로 중단
- `s3_run`: skipped — 선행 critical 단계 실패로 중단
- `s4_assert`: skipped — 선행 critical 단계 실패로 중단
- `s5_write`: skipped — 선행 critical 단계 실패로 중단
