# Suno Optimizer (suno-optimizer)

루루 원정대 정예 요원 카이(설계)·타오(실행) 팀 제작. Suno 최적 사용을 위한 정형 양식과 CLI 도구다.
입력(주제·장르·분위기·보컬·언어·길이·캐릭터·버전)을 받아 Suno 제출용 스타일 프롬프트, 가사 골격,
효과 태그, Exclude Styles를 조립하고, 기존 검수소와 자체 린터로 검수하며, 토너먼트 연동 변형을 만든다.

- 설계 근거: `RESEARCH.md` (리오 조사, 2026-12-16) — 버전별 글자 수 제한, 태그 순서=가중치,
  디스크립터 4~7개 sweet spot, v6 프로듀서 브리프, Exclude 분리, 실패 4대 패턴
- 실행 환경: Python 3 표준 라이브러리만 사용
- 연동 자산: `../suno_checker.py`(검수 게이트), `../theme-identity/bibles.json`(캐릭터 바이블 65명),
  `../prompt-tournament/tournament.py`(변형 생성 엔진)

## 파일 구성

```
suno-optimizer/
├── SUNO_FORM.md          # 정형 양식 문서 (입력 항목·조립 순서·가사 구조·태그 사전·체크리스트)
├── suno_optimizer.py     # 본체 CLI (build/check/variants/tags)
├── test_composite.py     # 강화 검수 복합 테스트 (변수 V1~V10 + 메가 V-C)
├── RESEARCH.md           # 리오 조사 보고서 (설계 근거)
├── README.md
└── samples/
    ├── input_luan.json   # 루안 테마송 입력
    ├── input_kpop.json   # K-Pop 스위치업 입력
    ├── luan/             # 루안 테마송 빌드 (build.json/style.txt/lyrics.txt/exclude.txt/check_report.txt)
    ├── luan_v6/          # 같은 곡의 v6 프로듀서 브리프 빌드
    ├── kpop/             # K-Pop 스위치업+코드스위칭 빌드
    ├── base.json         # 토너먼트 base (variants --base-out 산출물)
    └── variants.json     # 토너먼트 변형 12개 (checker 12/12 통과)
```

## 사용법

```bash
cd ~/workspace/crew-tools/music/suno-optimizer

# 1) 빌드: 입력 JSON 또는 플래그 -> Style + 가사 골격 + Exclude
python3 suno_optimizer.py build samples/input_luan.json --out-dir samples/luan
python3 suno_optimizer.py build --topic "별빛 항해" --character 루안 --version v6

# 2) 검수: suno_checker + 자체 린터 (종료 0=통과, 1=실패, 2=입력 오류)
python3 suno_optimizer.py check samples/luan/build.json
python3 suno_optimizer.py check --lyrics my.txt --style "k-pop, female vocal" --version v5

# 3) 변형 실험: 토너먼트 연동 변형 -> 블라인드 투표
python3 suno_optimizer.py variants samples/input_luan.json -n 12 --seed 42 -o samples/variants.json
python3 ../prompt-tournament/tournament.py page samples/variants.json -o vote.html

# 4) 효과 태그 사전 조회
python3 suno_optimizer.py tags --genre ballad --mood dreamy
```

Suno에는 공식 API가 없어 제출은 수동이다. 빌드 산출물의 `suno_fields`(title/style_of_music/lyrics/exclude_styles)를
Suno Custom 모드에 붙여넣고, 완성 곡은 `../music_archive.py`에 등록, 캐릭터 곡은 `../theme-identity/`로 바이블 대조한다.

## 양식 요약 (상세: SUNO_FORM.md)

- **버전 프로파일**: v4(Style 200자·Lyrics 3,000자) / v4.5(대화형 서술) / v5·v5.5(디스크립터) / v6(프로듀서 브리프).
  초과분은 경고 없이 잘리므로 핵심을 앞에 배치한다.
- **태그 순서 = 가중치**: `(sung in Korean)` → Genre → Mood → Instruments → Vocals → Production → BPM.
  디스크립터 4~7개가 sweet spot, 8개 이상은 희석된다.
- **가사 구조 표준**: `[Intro] → [Verse 1] → [Pre-Chorus] → [Chorus] → [Verse 2] → [Bridge] → [Final Chorus] → [Outro]`
  (+ v5.5/v6 파이프 큐와 `[End | clean ending]`). 코러스는 전문 반복, 한 줄 6~12음절, 괄호는 백킹보컬.
- **부정 프롬프트**: Style 안 `no …` 금지. Exclude Styles에 평문 1~5개, Style과 모순 검사.
- **한국어**: 한글 원문 + `sung in Korean` 첫 태그, 틀리는 단어만 `pronunciation_fixes`로 음절 하이픈 교정.
- **믹싱 태그**: 품질 판정어(`professional`/`mastered`)는 무효 — `plate reverb`, `punchy snare` 같은 소리 묘사로.
- **K-Pop**: 스위치업(랩 벌스·댄스 브레이크 섹션 큐), 그룹보컬, 한·영 코드스위칭(영어 훅 분리) 지원.

## 실제 실행 결과 (2026-12-16)

### 예시 곡 1: 루안 테마송 "별빛 항해" (v5.5, 바이블 연동)

- Style (164자, 디스크립터 7개): `sung in Korean, heroic orchestral, epic, brass & choir, bright powerful tenor male vocal with powerful belt delivery, grand hall reverb with powerful brass, 126 BPM`
- 바이블 연동: 장르 heroic orchestral, 모티프 brass & choir, 음색 bright powerful, BPM 126 (범위 114~139 중앙값)
- Exclude Styles: `off-key vocals, female vocals, trap hi-hats, edm drops` (바이블 금지 + 성별 잠금 + 장르 가드)
- 가사: 표준 8단 구조 + 파이프 큐 + `[End | clean ending]`, 후렴 "루안 함께 가자" 전문 2회 반복
- 검수: **PASS** (ERROR 0 / WARN 0 / INFO 1 — 후렴 반복 확인). 리포트: `samples/luan/check_report.txt`

### 예시 곡 2: 같은 곡 v6 프로듀서 브리프

`Sung in Korean. Epic heroic orchestral, around 126 BPM. Brass & choir carries the verse and opens up in the chorus; … Close-miked vocal clearly above the band … clean final stop.` — 검수 PASS.

### 예시 곡 3: K-Pop 스위치업 "별빛 무대"

그룹보컬 + 랩 벌스(Verse 3) + 댄스 브레이크(Instrumental) + 영어 훅 코드스위칭 구조 — 검수 PASS.

### 토너먼트 변형

루안 입력으로 변형 12개 생성 (seed 42). 바이블 정체성(모티프 악기·보컬 음색)은 고정하고
장르·무드·프로덕션·BPM만 실험. **checker 12/12 통과**, `tournament.py page` 호환 확인 (18경기 대진 생성).

## 강화 검수 이력 (루안 강화 프로토콜)

변수 10종 + 복합 메가 1종을 하나의 복합 테스트(`test_composite.py`)로 검사한다. 전부 통과해야 PASS다.

| 변수 | 내용 | 결과 |
|---|---|---|
| V1 | 버전별 글자 수 제한 (v4 Style 200·Lyrics 3,000, 초과 검출) | PASS |
| V2 | 태그 충돌 없음 (적대적 입력 5종 해소 + 외부 모순 검출) | PASS |
| V3 | 구조 태그 완결성 (8단 순서·코러스 전문 반복·파이프 큐·[End]) | PASS |
| V4 | 보컬 태그 일관성 (바이블 성별 매핑·인스트루멘털·누락 검출) | PASS |
| V5 | 금지 아티스트명 없음 (BTS·Taylor Swift·모방 패턴 정화) | PASS |
| V6 | 바이블 연동 정확성 (루안·테오 장르/모티프/음색/BPM/금지 요소) | PASS |
| V7 | 언어 태그 (sung in Korean 첫 태그·발음 교정·누락 경고) | PASS |
| V8 | 효과 태그 유효성 (사전 내·디스크립터 4~7·순서·Exclude 규칙) | PASS |
| V9 | 깨진 입력 13종 (전부 종료 2·트레이스백 없음 + 양성 대조) | PASS |
| V10 | checker 통과 + 버전 프로파일 5종 + 토너먼트 연동 + K-Pop | PASS |
| V-C | 복합 메가 (바이블+v6+적대적 extra 동시 투입) | PASS |

- **1차 검사: 7/11** — 실패 4건: ① v6 브리프의 "short instrumental outro" 문구가 검수소의
  태그 충돌 규칙(instrumental↔vocal)에 걸림 ② 테스트의 태그 표기 비교 오류 2건
  ③ female vocal 부분 문자열 오탐.
- **강화**: 브리프 문구 조정 + 서술형 스타일은 디스크립터 버전으로 태그 의미를 검수하도록
  검수 경로 분리(문장은 린터가 검사), 테스트 비교를 단어 경계·대괄호 표기로 정밀화.
  추가로 Exclude 모순 판정을 토큰 전체 일치로 정밀화(성별 잠금 오제외 수정),
  가사 주제 절단을 단어 경계 방식으로 개선.
- **2차 검사: 11/11 PASS** → **3차 재검사: 11/11 PASS** 유지.
- 재검사: `python3 test_composite.py --round N` (종료 코드 0=통과, `--verbose` 상세).

## 종료 코드

- `0` — 정상 / 검수 통과
- `1` — 검수 실패 (ERROR 있음)
- `2` — 입력 오류 (깨진 JSON, 없는 파일·캐릭터, 알 수 없는 버전·보컬 등). 트레이스백 없이 `오류: …` 안내만 출력

## Exclude 없는 모드 (--no-exclude)

Suno 화면에 Exclude Styles 필드가 없을 때 사용한다. 제외 항목을 긍정 치환 태그로 바꿔 Style에 녹인다.
예: `female vocals` → `confident male lead vocal`, `trap hi-hats` → `live acoustic drums`,
`edm drops` → `orchestral arrangement`, `autotune` → `natural unprocessed vocal`.
사용법: `python3 suno_optimizer.py build input.json --no-exclude --out-dir samples/out`
검수: V11 변수로 검증 (12/12 통과).
치환 태그는 새 디스크립터로 얹지 않고 보컬·악기·프로덕션 슬롯에 녹이며, 이미 담긴 치환은 중복으로 넣지 않는다.
BPM 슬롯은 보호되어 치환 때문에 밀려나지 않는다. `off-key vocals`는 `pitch-perfect vocal`로 치환된다.
