# 루루 크루 음악·콘텐츠부 보조 프로그램

음악·콘텐츠부(부서장 리라) 제작팀이 만든 CLI 도구 2종이다. Suno 제출 전 검수와 곡 아카이브/릴리즈 준비를 자동화한다.

- 실행 환경: Python 3.12, 표준 라이브러리만 사용 (추가 패키지 설치 불필요). Pillow/numpy/scipy/requests 설치 여부를 확인했으나 이 도구들은 표준 라이브러리만으로 동작한다.
- 위치: `~/workspace/crew-tools/music/`

---

## 1. suno_checker.py — Suno 사전 검수 게이트

가사 텍스트와 스타일 태그를 입력받아 Suno 제출 전에 문제를 잡아내는 검수 게이트다.

### 사용법

```bash
cd ~/workspace/crew-tools/music

# 기본 검수
python3 suno_checker.py lyrics.txt --style "k-pop, female vocal, upbeat"

# 리포트 파일로 저장
python3 suno_checker.py lyrics.txt --style "k-pop, female vocal, upbeat" --report report.txt

# 스타일을 파일에서 읽기 + JSON 출력
python3 suno_checker.py lyrics.txt --style-file style.txt --json

# 엄격 모드 (후렴 부족을 ERROR로 승격)
python3 suno_checker.py lyrics.txt --style "ballad, piano" --strict

# 표준입력으로 가사 전달
cat lyrics.txt | python3 suno_checker.py - --style "k-pop, female vocal"
```

### 입력 형식

- 가사 파일: UTF-8 텍스트. 구조 태그는 한 줄에 `[Verse 1]`, `[Chorus]`처럼 단독으로 적는 형식을 기본으로 하되, `[Chorus] 가사...`처럼 태그와 가사가 같은 줄에 있는 인라인 형식, `[Final Chorus]`, `[Verse 1: 도입]`, `[Chorus x2]` 같은 변형 표기도 구조 태그로 인정한다.
- 스타일 태그: 쉼표로 구분한 문자열 (예: `k-pop, female vocal, upbeat, bright synth`). `--style-file`로 파일에서 읽을 수도 있다.

### 점검 항목

| 항목 | 판정 |
|---|---|
| 구조 태그 누락 ([Verse]/[Chorus] 없음) | ERROR |
| [Intro]/[Bridge]/[Outro] 없음 | WARN |
| 빈 가사 (빈 파일·공백만 `EMPTY_LYRICS`, 태그만 있고 가사 내용 없음 `NO_LYRICS_CONTENT`) | ERROR |
| 지나치게 긴 줄 (기본 80자 초과) | ERROR (60자 초과 WARN) |
| 후렴 반복 부족 (기본 최소 2회, [Final Chorus]도 후렴으로 집계) | WARN (`--strict` 시 ERROR) |
| 후렴 가사가 매번 다름 / 빈 섹션 / 알 수 없는 태그 | WARN |
| 구조 태그 연속 중복, 번호 없는 Verse 과다 반복 | WARN |
| 스타일 태그 중복 (대소문자·하이픈 변형 포함: K-Pop == kpop) | ERROR |
| 스타일 태그 충돌 (male↔female vocal/voice, instrumental↔vocal, slow ballad↔fast 등. `no vocals` 단독은 오탐하지 않음) | ERROR |
| 실존 아티스트 이름 언급 (가사/스타일, 차단 목록 내장. 영문 이름은 단어 경계 검사, `queen` 같은 일반명사는 가사에서 대문자 고유명사 표기일 때만 감지) | ERROR |
| 가사/스타일 길이 과다 | WARN |

### 출력 형식

- 화면에 검수 리포트를 출력한다: 판정(PASS/FAIL), ERROR/WARN 건수, 구조 태그 분포, 후렴 횟수, 항목별 문제 목록(코드 포함).
- `--report 파일` 지정 시 같은 리포트를 파일로 저장한다.
- `--json` 지정 시 `verdict`, `exit_code`, `issues[]`, `stats`를 담은 JSON을 출력한다 (자동화 연동용).

### 종료 코드

- `0` — 통과 (ERROR 없음. WARN만 있으면 0)
- `1` — 실패 (ERROR 1건 이상, 제출 불가)
- `2` — 입력 오류 (파일 없음 등)

### 옵션

- `--max-line-len N` 한 줄 최대 글자 수 (기본 80)
- `--warn-line-len N` 한 줄 권장 글자 수 (기본 60)
- `--min-chorus N` 권장 최소 후렴 횟수 (기본 2)
- `--strict` 엄격 모드

### 테스트 결과 (실행 검증 완료)

- 정상 샘플 `samples/good_lyrics.txt` + 스타일 `k-pop, female vocal, upbeat, bright synth, adventure`
  → `판정: PASS | ERROR 0건 / WARN 0건`, 종료 코드 `0`, 리포트 `samples/good_report.txt`
- 문제 샘플 `samples/bad_lyrics.txt` (구조 태그 없음, 101자 긴 줄, BTS/아이유 언급) + 충돌 스타일
  → `판정: FAIL | ERROR 10건 / WARN 3건`, 종료 코드 `1`, 리포트 `samples/bad_report.txt`
  - 감지된 ERROR: `NO_STRUCT_TAGS`, `MISSING_VERSE`, `MISSING_CHORUS`, `LONG_LINE`, `STYLE_TAG_DUP`, `STYLE_CONFLICT`×2, `ARTIST_MENTION`×2, `ARTIST_MENTION_STYLE`
- 후렴 1회 샘플: 기본 모드 WARN으로 종료 코드 0, `--strict` 모드 ERROR로 승격되어 종료 코드 1 확인
- 강화 검수 (2026-12-16): 변수 S1~S10 + 복합 메가 케이스 S-C를 `test_composite.py`로 검사. 1차 FAIL([Final Chorus]·인라인 태그 미인정, 태그만 있는 가사 통과, male/female voice 충돌 누락, 일반명사 queen 오탐) → 기능 강화 → 2차 전 변수 PASS. 상세는 아래 "강화 검수 프로토콜 결과" 참조

---

## 2. music_archive.py — 곡 아카이브 + SNS/릴리즈 킷 생성

SQLite에 곡 메타데이터(제목·장르·가사 요약·프롬프트·제작일·링크 등)를 등록·조회하고, 등록된 곡으로 SNS 소개 문구·해시태그·릴리즈 킷을 자동 생성한다.

### 사용법

```bash
cd ~/workspace/crew-tools/music

# 곡 등록
python3 music_archive.py add --title "별빛 원정대" --genre "K-pop" \
  --lyrics-summary "별을 향해 떠나는 모험과 우정을 노래한 신나는 곡" \
  --lyrics-file samples/good_lyrics.txt \
  --prompt "k-pop, female vocal, upbeat, bright synth, adventure" \
  --mood "신나는 모험" --bpm 128 --date 2026-12-16 \
  --link "https://suno.com/song/sample-starlight"

# 목록 / 상세 / 검색 / 통계
python3 music_archive.py list
python3 music_archive.py list --genre K-pop
python3 music_archive.py show 1
python3 music_archive.py search 별빛
python3 music_archive.py stats

# SNS 문구 생성 (instagram/youtube/twitter/tiktok/all)
python3 music_archive.py sns 1 --platform instagram
python3 music_archive.py sns 1 --platform all

# 릴리즈 킷 생성 (Markdown 파일 저장)
python3 music_archive.py release-kit 1 --out samples/release_kit_1.md

# 삭제 (확인 프롬프트, --yes로 생략)
python3 music_archive.py delete 1 --yes

# 다른 DB 사용
python3 music_archive.py --db /path/to/other.db list
```

### 입력/출력 형식

- DB: 기본 `music_archive.db` (스크립트와 같은 폴더). 테이블 `songs`에 `title, genre, lyrics_summary, lyrics, prompt, mood, bpm, created_date, link, artist, notes, created_at` 저장.
- `add`: `--title` 필수(공백 제목 거부), 나머지는 선택. `--lyrics-file`로 가사 파일을 넣으면 가사 전문이 저장되고, `--lyrics-summary`가 비어 있으면 가사 첫 줄들에서 요약을 자동 생성한다. `--date` 미지정 시 오늘 날짜이며, 날짜는 실제 존재하는 `YYYY-MM-DD`만 허용한다. `--bpm`은 30~300 범위만 허용한다. 동일 제목·동일 제작일 곡이 이미 있으면 중복으로 거부하며(종료 코드 2), 의도한 재등록은 `--allow-duplicate`로 허용한다. `--json` 지정 시 stdout에는 순수 JSON만 출력한다.
- `list/show/search`: 표/상세 텍스트 출력. `--json` 옵션으로 JSON 출력 가능. 검색 키워드의 `%`·`_`는 와일드카드가 아닌 리터럴로 취급한다. `list --limit`은 1 이상만 허용한다.
- `delete`: 확인 프롬프트에서 입력이 없으면(EOF) 취소로 처리하고 곡을 보존한다.
- `sns`: 플랫폼별 소개 문구 + 자동 해시태그(제목·장르·분위기·기본 태그 조합)를 출력한다.
- `release-kit`: 곡 정보, 한 줄 소개, 보도자료용 소개, 제작 프롬프트, 가사, 플랫폼별 SNS 문구, 해시태그, 크레딧을 담은 Markdown을 출력하고 `--out` 지정 시 파일로 저장한다. `--out`이 폴더면 `release_kit_<id>_<제목>.md`로 저장한다.

### 종료 코드

- `0` — 정상 완료
- `1` — 대상 곡을 찾을 수 없음 (없는 ID 조회/삭제/SNS/릴리즈 킷)
- `2` — 입력 오류 (가사 파일 없음 등)

### 테스트 결과 (실행 검증 완료)

- 샘플 곡 2건 등록:
  - ID 1 「별빛 원정대」 (K-pop, 2026-12-16, BPM 128, 가사 파일 포함)
  - ID 2 「달빛 서재」 (Ballad, 2026-12-15, BPM 72)
- `list` → 2곡 표 출력, `show 1` → 상세 출력, `search 별빛` → 1건, `stats` → 총 2곡 (K-pop 1, Ballad 1) 확인
- `sns 1 --platform instagram` → 소개 문구와 해시태그 `#별빛원정대 #루루크루 #AI음악 #Suno #신곡 #음악추천 #Kpop #케이팝 #아이돌 #신나는 #모험 #별빛` 생성 확인
- `release-kit 1 --out samples/release_kit_1.md` → 릴리즈 킷 Markdown 파일 생성 확인
- 없는 ID 조회 `show 999` → 종료 코드 1 확인
- 강화 검수 (2026-12-16): 변수 M1~M10을 `test_composite.py`로 검사(임시 DB 사용, 실제 DB 무오염 확인). 1차 FAIL(공백 제목 등록 허용, 중복 등록 허용, 검색 와일드카드 누출, `add --json` 비순수 출력, 잘못된 날짜/BPM 허용, 삭제 프롬프트 EOF 크래시) → 기능 강화 → 2차 전 변수 PASS. 상세는 아래 "강화 검수 프로토콜 결과" 참조

---

## 권장 워크플로

1. 가사/스타일 작성
2. `suno_checker.py`로 검수 → 종료 코드 0일 때만 Suno 제출
3. Suno 생성 후 `music_archive.py add`로 등록 (프롬프트·링크 기록)
4. `music_archive.py release-kit <id>`로 릴리즈 킷 생성해 SNS 게시

## 강화 검수 프로토콜 결과 (2026-12-16 소급 적용)

비전검사기 방식 강화 검수: 프로그램마다 테스트 변수 10가지를 정해 하나의 복합 테스트 세트로 한 번에 검사하고, 정상 케이스를 섞어 오탐까지 확인한다. 전부 정확히 잡아야 통과이며, 실패하면 기능을 강화한 뒤 복합 문제 전체를 다시 검사한다.

- 재검사 스크립트: `python3 test_composite.py` (종료 코드 0=전부 통과, 1=실패 있음, `--verbose`로 상세). music_archive 검사는 임시 DB만 쓰고 실제 DB 해시 무변경을 함께 검증한다.
- suno_checker 변수: S1 [Verse] 누락 / S2 [Chorus] 누락 / S3 긴 줄(100자+ ERROR·70자 WARN 경계) / S4 후렴 1회(기본 WARN·strict ERROR) / S5 스타일 중복(변형 포함) / S6 male↔female 충돌(voice 변형 포함) / S7 instrumental↔vocal 충돌(`no vocals` 오탐 방지 포함) / S8 실존 아티스트 언급(가사+스타일) / S9 빈 가사(빈 파일·공백·태그만) / S10 정상 통과·오탐 없음(정상 샘플·[Final Chorus]·인라인 태그·일반명사 queen·콜론 태그) + S-C 복합 메가 케이스(결함 공존 시 단일 실행 전수 감지)
- music_archive 변수: M1 없는 ID / M2 필수 필드 누락·빈 제목 / M3 중복 제목 / M4 검색 무결과·와일드카드 리터럴 / M5 릴리즈 킷 생성 / M6 등록·조회 라운드트립 / M7 없는 가사 파일 / M8 잘못된 날짜·BPM·limit / M9 삭제 동작 / M10 SNS 문구 생성
- 경과: 1차 검사 FAIL (suno_checker 8/11, music_archive 1/10 — 연쇄 실패 포함) → 양쪽 기능 강화 → 2차 검사에서 suno_checker 11/11, music_archive 10/10 전부 PASS, 실제 DB 무오염 확인. 기존 샘플 회귀(good PASS·bad ERROR 10건)도 유지됨.

## 파일 구성

```
music/
├── suno_checker.py      # Suno 사전 검수 게이트
├── music_archive.py     # 곡 아카이브 + SNS/릴리즈 킷 CLI
├── test_composite.py    # 강화 검수 복합 테스트 세트 (재검사 스크립트)
├── music_archive.db     # 테스트 곡 2건이 등록된 SQLite DB
├── README.md
└── samples/
    ├── good_lyrics.txt  # 정상 가사 샘플
    ├── bad_lyrics.txt   # 문제 가사 샘플
    ├── good_report.txt  # 정상 샘플 검수 리포트 (PASS)
    ├── bad_report.txt   # 문제 샘플 검수 리포트 (FAIL)
    └── release_kit_1.md # ID 1 릴리즈 킷 샘플
```
