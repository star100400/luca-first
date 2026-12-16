# Suno 프롬프트 토너먼트 기여도 리포트 — 별빛 원정대 — Suno 프롬프트 토너먼트

- 세대: 1 / 변형 12개 / 대결 18경기 (무승부 5경기)
- Elo 설정: 초기 1500, K=32, 무승부 0.5점
- 우승 후보: **G** (Elo 1545.8, 3승 0패 0무)
- 우승 스타일 프롬프트: `k-pop, upbeat, bright synth, female vocal, fast tempo, spacious reverb`

## Elo 순위표

| 순위 | 라벨 | Elo | 승 | 패 | 무 | 경기 | 승률 | 스타일 프롬프트 |
|---:|:---:|---:|---:|---:|---:|---:|---:|---|
| 1 | G | 1545.8 | 3 | 0 | 0 | 3 | 100.0% | k-pop, upbeat, bright synth, female vocal, fast tempo, spacious reverb |
| 2 | E | 1543.7 | 3 | 0 | 0 | 3 | 100.0% | k-pop, upbeat, bright synth, female vocal, fast tempo, polished production |
| 3 | L | 1529.9 | 2 | 0 | 1 | 3 | 83.3% | lofi, upbeat, bright synth, female vocal, fast tempo, polished production |
| 4 | K | 1514.6 | 1 | 0 | 2 | 3 | 66.7% | rock, upbeat, bright synth, female vocal, fast tempo, vintage tape |
| 5 | I | 1514.1 | 1 | 0 | 2 | 3 | 66.7% | k-pop, upbeat, bright synth, female vocal, fast tempo, raw live feel |
| 6 | H | 1501.4 | 1 | 1 | 1 | 3 | 50.0% | k-pop, upbeat, piano, female vocal, fast tempo, polished production |
| 7 | J | 1500.7 | 1 | 1 | 1 | 3 | 50.0% | folk, upbeat, bright synth, female vocal, fast tempo, polished production |
| 8 | B | 1487.4 | 0 | 1 | 2 | 3 | 33.3% | k-pop, hopeful, bright synth, female vocal, fast tempo, spacious reverb |
| 9 | C | 1482.6 | 1 | 2 | 0 | 3 | 33.3% | k-pop, upbeat, bright synth, instrumental, fast tempo, polished production |
| 10 | A | 1469.4 | 0 | 2 | 1 | 3 | 16.7% | k-pop, energetic, bright synth, female vocal, mid tempo, polished production |
| 11 | D | 1456.1 | 0 | 3 | 0 | 3 | 0.0% | k-pop, upbeat, bright synth, female vocal, slow tempo, polished production |
| 12 | F | 1454.2 | 0 | 3 | 0 | 3 | 0.0% | k-pop, dark, bright synth, female vocal, fast tempo, polished production |

## 요소별 기여도

승률은 해당 요소값을 가진 변형이 참여한 대결에서 (승 + 0.5×무) / 경기로 계산한다. 리프트는 승률에서 무작위 기준선 50%를 뺀 값이다.

### 장르 (genre)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| lofi | 83.3% | +33.3%p | 2 | 0 | 1 | 3 | 1529.9 | L |
| rock | 66.7% | +16.7%p | 1 | 0 | 2 | 3 | 1514.6 | K |
| folk | 50.0% | +0.0%p | 1 | 1 | 1 | 3 | 1500.7 | J |
| k-pop | 44.4% | -5.6%p | 9 | 12 | 6 | 27 | 1495.0 | A, B, C, D, E, F, G, H, I |

### 무드 (mood)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| upbeat | 61.1% | +11.1%p | 13 | 7 | 7 | 27 | 1509.9 | C, D, E, G, H, I, J, K, L |
| hopeful | 33.3% | -16.7%p | 0 | 1 | 2 | 3 | 1487.4 | B |
| energetic | 16.7% | -33.3%p | 0 | 2 | 1 | 3 | 1469.4 | A |
| dark | 0.0% | -50.0%p | 0 | 3 | 0 | 3 | 1454.2 | F |

### 악기 (instrument)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| bright synth | 50.0% | +0.0%p | 12 | 12 | 9 | 33 | 1499.9 | A, B, C, D, E, F, G, I, J, K, L |
| piano | 50.0% | +0.0%p | 1 | 1 | 1 | 3 | 1501.4 | H |

### 보컬 (vocal)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| female vocal | 51.5% | +1.5%p | 12 | 11 | 10 | 33 | 1501.6 | A, B, D, E, F, G, H, I, J, K, L |
| instrumental | 33.3% | -16.7%p | 1 | 2 | 0 | 3 | 1482.6 | C |

### 템포 (tempo)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| fast tempo | 58.3% | +8.3%p | 13 | 8 | 9 | 30 | 1507.4 | B, C, E, F, G, H, I, J, K, L |
| mid tempo | 16.7% | -33.3%p | 0 | 2 | 1 | 3 | 1469.4 | A |
| slow tempo | 0.0% | -50.0%p | 0 | 3 | 0 | 3 | 1456.1 | D |

### 질감/프로덕션 (texture)

| 요소값 | 승률 | 리프트 | 승 | 패 | 무 | 경기 | 평균 Elo | 보유 라벨 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| spacious reverb | 66.7% | +16.7%p | 3 | 1 | 2 | 6 | 1516.6 | B, G |
| raw live feel | 66.7% | +16.7%p | 1 | 0 | 2 | 3 | 1514.1 | I |
| vintage tape | 66.7% | +16.7%p | 1 | 0 | 2 | 3 | 1514.6 | K |
| polished production | 41.7% | -8.3%p | 8 | 12 | 4 | 24 | 1492.3 | A, C, D, E, F, H, J, L |

## 인사이트

- 장르에서는 `lofi`가 승률 83.3%(3경기)로 가장 강했고, `k-pop`는 44.4%로 가장 약했다.
- 무드에서는 `upbeat`가 승률 61.1%(27경기)로 가장 강했고, `dark`는 0.0%로 가장 약했다.
- 악기에서는 요소값 간 승률 차이가 없어 (50.0%) 이번 세대에서는 승패를 가른 요소로 보기 어렵다.
- 보컬에서는 `female vocal`가 승률 51.5%(33경기)로 가장 강했고, `instrumental`는 33.3%로 가장 약했다.
- 템포에서는 `fast tempo`가 승률 58.3%(30경기)로 가장 강했고, `slow tempo`는 0.0%로 가장 약했다.
- 질감/프로덕션에서는 `spacious reverb`가 승률 66.7%(6경기)로 가장 강했고, `polished production`는 41.7%로 가장 약했다.
- 다음 세대 추천: 우승 프롬프트 `k-pop, upbeat, bright synth, female vocal, fast tempo, spacious reverb`를 축으로, 각 요소 1위 값을 조합한 교배 자손을 우선 시험하세요 (`evolve` 명령이 자동 생성).

## 방법론 메모

- 블라인드 투표: 투표 페이지는 익명 라벨만 표시하므로 프롬프트 선입견이 개입하지 않는다.
- Elo는 대결 순서대로 순차 갱신되며, 동점(무승부)은 양쪽 0.5점으로 처리된다.
- 요소 기여도는 상관 지표다. 요소가 함께 바뀌는 변형이 많으면 개별 효과와 교호작용이 섞이므로, 표본이 적은 요소값은 다음 세대에서 단독 치환으로 재검증하는 것이 좋다.

생성: tournament.py report (2026-12-16T08:43:40)
