# 임무 그래프 예보관 (mission_graph.py)

루루 크루 운영·지원부 특화 기능. 임무의 작업·의존성·예상 소요 시간을 DAG로
모델링해 임계경로(CPM)를 계산하고, 병목을 미리 예보하며, 특정 작업이 실패했을 때
영향 범위와 복구 플레이북을 생성한다. 게이트 중심 계층 운영의 "임무 그래프 배치"
단계를 지원하는 도구다.

## 사용법

```bash
# 임계경로 + 병목 예보 (텍스트 출력)
python3 mission_graph.py analyze sample_mission.json

# HTML 그래프 리포트 + JSON 결과 동시 출력
python3 mission_graph.py analyze sample_mission.json --html report.html --json result.json

# 가상 실패 주입: design 작업이 실패하면?
python3 mission_graph.py forecast sample_mission.json --fail design --html forecast.html

# 기존 도구 연동: 안건/게이트 데이터를 임무 정의로 변환
python3 mission_graph.py from-agenda ../data/agenda.json --out mission.json
python3 mission_graph.py from-gate ../data/missions.json --mission-id 1 --out mission.json
python3 mission_graph.py analyze mission.json
```

종료 코드: 0 = 성공, 1 = 실패(파일·검증 오류, 사이클 등), 2 = 사용법 오류.

## 임무 정의 형식 (JSON 또는 YAML)

```json
{
  "mission": {"title": "임무 제목"},
  "tasks": [
    {"id": "design", "title": "설계", "duration": 4,
     "depends_on": ["survey"], "owner": "카이", "resource": "설계석",
     "type": "code", "retryable": true, "alternatives": ["design_fast"]}
  ]
}
```

| 필드 | 설명 |
|---|---|
| `id` | 작업 고유 ID (중복 불가) |
| `title` | 작업 이름 |
| `duration` | 예상 소요 시간(시간, 0 이상 숫자. 0 = 마일스톤) |
| `depends_on` | 선행 작업 ID 목록 |
| `owner` / `resource` | 담당/자원. 자원 경합 탐지에 사용 (resource 없으면 owner) |
| `type` | mission_gate 유형 (image/code/records/info/music/ops). 복구 후 재검수 제안에 사용 |
| `retryable` | 재시도 가능 여부 (기본 true) |
| `alternatives` | 실패 시 대체할 작업 ID 목록 |

## 기능

1. **CPM 계산** — 작업별 earliest start/finish, latest start/finish, slack(여유),
   임계경로 작업 표시, 전체 예상 기간(makespan).
2. **병목 예보** — 임계경로 최장 작업, fan-out이 큰 단일 실패 지점 후보,
   임계 수렴점, 준임계(여유 작음) 작업, 같은 자원의 시간 겹침(자원 경합).
   `--fanout N`으로 fan-out 임계값 조정 (기본 3).
3. **가상 실패 주입** (`forecast --fail <작업>`) — 직접 영향(즉시 후행)과
   간접 영향(전이 후행), 무영향 작업을 분류하고, 실패 후 완주 가능한 부분의
   기간을 계산한다.
4. **복구 플레이북** — 재시도(추가 소요·여유 흡수 가능 여부), 대체 경로
   (대체 작업으로 치환해 CPM 재계산한 기간 변화), 부분 우회(다른 선행이 있는
   후행 작업), 에스컬레이션·게이트 재검수 제안을 자동 생성한다.
5. **HTML 리포트** — 외부 CDN 없이 인라인 SVG로 그린 DAG + CPM 표 + 병목 +
   플레이북을 담은 단일 HTML 파일. 임계경로는 빨강, 실패 작업은 검정,
   직접 영향 노랑, 간접 영향 보라로 표시한다.
6. **JSON 출력** — `--json`으로 기계 판독용 결과를 저장해 다른 도구와 연동한다.

## 기존 도구 연동

- `from-agenda`: `agenda_tracker.py`의 `data/agenda.json`에서 미완료 안건을
  작업으로 변환한다 (기간은 우선순위로 추정: high 4h / normal 2h / low 1h).
  변환 후 `depends_on`을 직접 채우면 의존성 분석이 가능해진다.
- `from-gate`: `mission_gate.py`의 `data/missions.json` 임무 1건의 체크리스트를
  직렬 DAG로 변환한다 (통과 항목 0.5h, 미통과 1h). 게이트 완료까지 남은
  임계경로를 예보할 수 있다.
- 복구 플레이북은 실패 작업의 `type`에 맞는 mission_gate 체크리스트 재검수를
  제안한다.

## 검수

```bash
python3 test_composite.py
```

강화 검수 프로토콜에 따라 변수 10종(CPM 정확성, 사이클 탐지, 없는 의존성 거부,
중복 ID 거부, 잘못된 duration 거부, 병목 예보, 실패 영향 분류, 복구 플레이북,
HTML 리포트, YAML·연동 변환)을 하나의 복합 문제로 한 번에 전부 검증한다.
전부 통과해야 종료 코드 0이다.

샘플: `sample_mission.json` — 특화 기능 개발 파이프라인 8개 작업
(makespan 17h, 임계경로 survey → design → impl_a → test → report).
