# Suno 프롬프트 토너먼트 (prompt-tournament)

루루 크루 음악·콘텐츠부 제작 요원 미아 제작. Suno 스타일 프롬프트의 요소(장르·무드·악기·보컬·템포·질감)를 바꿔가며 어떤 조합이 실제로 먹히는지 블라인드 청취 대결로 검증하고, 세대를 거듭하며 프롬프트를 진화시키는 CLI 도구다.

- 실행 환경: Python 3 표준 라이브러리만 사용 (추가 패키지 불필요)
- 위치: `~/workspace/crew-tools/music/prompt-tournament/`
- 기존 자산 연계: 스타일 태그 체계와 충돌 규칙은 `../suno_checker.py`를 계승한다. 우승 프롬프트는 `suno_checker.py` 검수를 거쳐 제출하고, 완성 곡은 `../music_archive.py`에 등록하는 워크플로를 권장한다.

## 핵심 전제 — 음원은 수동 연결

Suno에는 공식 API가 없어 음원을 자동 생성·연결할 수 없다. 이 도구는 프롬프트 변형 생성부터 투표·순위·진화까지를 자동화하고, 음원 제작과 연결만 사용자가 수동으로 수행한다:

1. `variants`가 만든 각 변형의 스타일 프롬프트를 Suno에 붙여넣어 곡을 생성한다.
2. 투표 페이지(`vote.html`)에서 라벨별 음원 파일(mp3/wav 등)을 업로드하거나 URL을 붙여넣어 연결한다.
3. 블라인드 투표 후 `results.json`을 내려받아 `elo`·`evolve`·`report`에 사용한다.

## 사용법

```bash
cd ~/workspace/crew-tools/music/prompt-tournament

# 1) 기본 프롬프트에서 익명 변형 12개 생성
python3 tournament.py variants base.json -n 12 --seed 42 -o variants.json

# 2) 블라인드 투표 페이지 생성 (브라우저로 열기)
python3 tournament.py page variants.json -o vote.html

# 3) 투표 결과로 Elo 순위표 계산
python3 tournament.py elo results.json --variants variants.json

# 4) 상위 프롬프트 교배·돌연변이로 다음 세대 생성
python3 tournament.py evolve results.json variants.json -o gen2.json

# 5) 요소별 기여도 리포트
python3 tournament.py report results.json variants.json -o report.md
```

## 입력 형식

### base.json (기본 프롬프트)

```json
{
  "title": "별빛 원정대 — Suno 프롬프트 토너먼트",
  "lyrics_theme": "별을 향한 모험과 우정",
  "elements": {
    "genre": "k-pop", "mood": "upbeat", "instrument": "bright synth",
    "vocal": "female vocal", "tempo": "fast tempo", "texture": "polished production"
  }
}
```

- `elements`: `genre / mood / instrument / vocal / tempo / texture` 중 최소 3개. 평면 형식(`{"genre": ..., "mood": ...}`)도 허용한다.
- `pools` (선택): 카테고리별 치환 후보를 직접 지정하면 기본 풀 대신 그 후보만 쓴다. 미지정 시 내장 풀(장르 10종, 무드 10종, 악기 10종, 보컬 6종, 템포 3종, 질감 6종)을 사용한다.
- `fixed` (선택): 치환하지 않을 카테고리 목록 (예: 장르는 고정하고 무드만 실험).
- `extra_tags` (선택): 모든 변형 스타일 프롬프트 뒤에 붙는 고정 태그.

### results.json (대결 결과)

투표 페이지가 내보내는 형식 그대로 사용한다. 수동 작성도 가능하다.

```json
{"tournament_id": "t-1-42", "matches": [
  {"a": "A", "b": "B", "winner": "A", "listen_a_sec": 6.2, "listen_b_sec": 5.1},
  {"a": "C", "b": "D", "winner": "draw"}
]}
```

`winner`는 승리 라벨 또는 `"draw"`. `left/right`, `"a"/"b"` 표기도 허용한다.

## 기능 상세

### variants — 변형 생성

- 원본 1개 + 요소 치환 변형으로 총 8~16개 생성 (범위 밖은 거부). 단일 치환과 이중 치환을 섞는다.
- 익명 라벨(A, B, C…) 배정을 시드 난수로 섞어 원본이 드러나지 않는다. 변형 JSON에는 라벨↔프롬프트 대응, 치환 내역(`changed`), 출처(`origin`)가 기록된다 (주최자용 파일 — 투표자에게 보여주지 말 것).
- 중복 시그니처와 스타일 충돌 조합(ballad+fast tempo, acoustic+edm 등 `suno_checker.py` 규칙)은 생성 단계에서 제외한다.
- `--seed`로 재현 가능. `-o` 미지정 시 JSON을 화면에 출력한다.

### page — 블라인드 투표 페이지

- 외부 의존성 없는 단일 HTML. 후보는 익명 라벨만 표시하고 프롬프트·요소 정보는 HTML에 포함되지 않는다 (테스트로 누출 0건 검증).
- 라운드 로빈 대진표: 기본 3라운드(변형 12개 → 18경기, 라벨당 3경기). `--rounds`로 조절.
- 최소 청취 시간(기본 4초, `--min-listen`): 양쪽 모두 기준 초 이상 재생해야 투표 버튼이 활성화되며, 청취 타이머가 실시간 표시된다.
- 왼쪽 승리 / 무승부 / 오른쪽 승리 투표, 직전 투표 취소, 진행률 표시.
- 결과 내보내기: `results.json` 다운로드 + 클립보드 복사 + 미리보기. 청취 시간도 함께 기록된다.

### elo — Elo 순위 계산

- 초기 1500, K=32 (둘 다 옵션 조절 가능). 기대 승률 `1/(1+10^(-ΔR/400))`로 대결 순서대로 순차 갱신.
- 무승부는 양쪽 0.5점. 순위 동률은 승수 → 라벨순으로 결정적으로 정렬한다.
- `--variants` 지정 시 라벨 유효성 검증과 스타일 프롬프트 표시. `--json`/`-o`로 기계 판독 출력.

### evolve — 진화

- Elo 상위 엘리트(기본 4개)를 무변경 보존하고, 나머지를 교배(약 60%)와 돌연변이로 채운다.
- 교배: 요소가 2개 이상 다른 엘리트 쌍을 골라 카테고리별로 양쪽 부모 요소를 섞는다. 양쪽 모두에서 물려받고 부모 어느 쪽과도 다른 자손만 채택한다.
- 돌연변이: 엘리트 하나의 요소 1개를 풀의 다른 값으로 치환한다.
- 다음 세대도 익명 라벨을 새로 섞어 배정하고 `parents`/`origin`/`changed`를 기록한다. 이후 `page`로 바로 다음 세대 투표를 열 수 있다.

### report — 요소별 기여도 리포트

- 마크다운 리포트: Elo 순위표, 카테고리별 요소값 표(승률·리프트·승패무·평균 Elo·보유 라벨), 인사이트, 방법론 메모.
- 승률은 (승 + 0.5×무)/경기, 리프트는 50% 기준선과의 차이. 표본 3경기 미만인 1위는 "표본 부족"으로 표시한다.
- 모든 변형이 같은 값인 카테고리는 "기여도 판정 불가"로 표기한다.

## 종료 코드

- `0` — 정상 완료
- `2` — 입력 오류 (깨진 JSON, 없는 파일, 미지 라벨, 자기 대결, 빈 결과, 변형 수 범위 초과 등). 트레이스백 없이 `오류: ...` 안내만 출력한다.

## 실제 실행 시연 (samples/)

`samples/base.json`(k-pop·upbeat·bright synth·female vocal·fast tempo·polished production)으로 전 과정을 실행했다.

| 단계 | 결과 |
|---|---|
| variants (-n 12, seed 42) | 변형 12개, 원본은 라벨 E에 숨음 (`samples/variants.json`) |
| page | 18경기 대진, 라벨당 3경기 (`samples/vote.html`) |
| 가상 대결 18경기 | 숨은 선호(신나는 무드·밝은 신스·빠른 템포·여성 보컬)로 승패 결정, 무승부 5경기 (`samples/results.json`) |
| elo | 1위 G 1545.8 (3전 전승), 2위 원본 E 1543.7, 최하위 F(dark) 1454.2 (`samples/elo.json`) |
| evolve | 세대 2: 엘리트 G·E·L·K 보존 + 교배 5 + 돌연변이 3 (`samples/gen2_variants.json`), 세대 2 투표 페이지도 생성 (`samples/vote_gen2.html`) |
| report | 무드 upbeat 61.1% vs dark 0%, 템포 fast 58.3% vs slow 0% 등 숨은 선호를 정확히 복원 (`samples/report.md`) |
| 교차 검수 | 우승 G 스타일(`k-pop, upbeat, bright synth, female vocal, fast tempo, spacious reverb`)을 `suno_checker.py`로 검수 → PASS (ERROR 0건) |

## 강화 검수 프로토콜 결과

변수 10종을 하나의 복합 테스트(`test_composite.py`)로 검사한다. 전부 통과해야 PASS다.

| 변수 | 내용 | 결과 |
|---|---|---|
| T1 | 변형 수 정확성 (8/12/16 정확, 7/17 거부) | PASS |
| T2 | 중복 변형 없음·치환 기록 정확·충돌 조합 없음 | PASS |
| T3 | 익명 라벨 유일성 (A~L 순열, 원본 정확히 1개) | PASS |
| T4 | HTML 필수 요소·타이머·내보내기·수동 업로드 안내·블라인드 누출 0·대진 커버리지 | PASS |
| T5 | Elo 계산 정확성 (수동 계산 C 1517.40 / A 1513.13 / B 1469.47 대조) | PASS |
| T6 | 동점 처리 (무승부 0.5점, 동률 유지, 타이브레이크 결정성) | PASS |
| T7 | 교배 요소 혼합 (양쪽 상속·부모와 상이·엘리트 부모) | PASS |
| T8 | 돌연변이 발생 (정확히 1요소 치환·풀 내 값)·엘리트 무변경 보존 | PASS |
| T9 | 기여도 리포트 (upbeat 92.9%·dark 7.1% 정확 판정, 단일값 판정 불가 표기) | PASS |
| T10 | 깨진 입력 8종 전부 종료 2·트레이스백 없음 + 양성 대조 | PASS |

- 경과: 1차 검사 9/10 (T9 테스트 기대값이 동일 무드 맞대결 무승부를 반영하지 못함 — 도구 출력 92.9%가 정답임을 확인하고 기대값을 정확 수치로 수정) → 2차 검사 10/10 PASS. 이후 인사이트 동률 문구를 다듬고 3차 재검사에서도 10/10 PASS 유지.
- 재검사: `python3 test_composite.py` (종료 코드 0=통과, `--verbose`로 상세).

## 파일 구성

```
prompt-tournament/
├── tournament.py        # 본체 CLI (variants/page/elo/evolve/report)
├── test_composite.py    # 강화 검수 복합 테스트 (변수 T1~T10)
├── README.md
└── samples/
    ├── base.json            # 샘플 기본 프롬프트
    ├── variants.json        # 세대 1 변형 12개
    ├── vote.html            # 세대 1 블라인드 투표 페이지
    ├── results.json         # 가상 대결 결과 18경기
    ├── elo.json             # Elo 순위표 JSON
    ├── gen2_variants.json   # 세대 2 변형 (엘리트 4+교배 5+돌연변이 3)
    ├── vote_gen2.html       # 세대 2 투표 페이지
    └── report.md            # 요소별 기여도 리포트
```
