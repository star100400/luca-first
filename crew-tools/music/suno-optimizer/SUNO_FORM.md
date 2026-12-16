# Suno 정형 양식 (SUNO_FORM)

루루 원정대 Suno 최적 사용 표준 양식. 근거: `RESEARCH.md` (리오 조사, 2026-12-16).
이 양식대로 입력하면 `suno_optimizer.py`가 Suno 제출용 Style / Lyrics / Exclude Styles를 조립하고,
`suno_checker.py` + 자체 린터로 검수한 뒤 제출한다.

---

## 1. 입력 항목 (정형 양식)

| 항목 | 필드 | 필수 | 허용값·예시 | 비고 |
|---|---|---|---|---|
| 주제 | `topic` | △ | "별빛 항해" | 캐릭터 지정 시 생략 가능 ("{캐릭터} 테마송"으로 대체) |
| 제목 | `title` | | "별빛 항해" | 생략 시 주제로 자동 생성. v4 80자 / 그 외 100자 제한 |
| 장르 | `genre` | | `k-pop`, `발라드`, `heroic orchestral` | 한국어 표기 가능. 넓은 `pop`은 서브장르로 자동 정제 |
| 분위기 | `mood` | | `upbeat`, `몽환`, `epic` | 생략 시 장르 기본 무드 |
| 보컬 | `vocal` | | `female`/`male`/`duet`/`choir`/`group`/`rap`/`instrumental` | 생략 시 바이블 음역→성별, 없으면 female. **항상 명시됨** (누락은 실패 패턴 3) |
| 언어 | `language` | | `ko`/`en`/`ja` | 기본 `ko`. 비영어는 Style 첫 태그 `sung in Korean/Japanese` 자동 삽입 |
| 길이 | `length` | | `short`/`standard`/`long` | 가사 구조 구간 수 결정 (§3) |
| 캐릭터 | `character` | △ | `루안`, `루카`, `리라` | 테마송 바이블(`theme-identity/bibles.json`) 연동 (§7) |
| BPM | `bpm` | | 40~220 정수 | 생략 시 바이블 범위 중앙값 또는 장르 범위+무드 이동 |
| 버전 | `version` | | `v4`/`v4.5`/`v5`/`v5.5`/`v6` | 기본 `v5.5`. 프로파일별 글자 수·문체 적용 (§2) |
| 훅 | `hook` | | "루안" | 후렴 핵심 문구. 생략 시 캐릭터명/주제 첫 단어 |
| 추가 태그 | `extra_tags` | | `["catchy hook"]` | 정화 후 낮은 우선순위로 추가 (아티스트명·품질어·부정어 자동 처리) |
| 제외 후보 | `avoid` | | `["autotune"]` | Exclude Styles 후보 |
| 발음 교정 | `pronunciation_fixes` | | `{"사랑해": "Sa-rang-hae"}` | 계속 틀리는 단어만 음절 하이픈 교정 (§6) |
| 코드스위칭 | `code_switching` | | `true`/`false` | 코러스 훅만 영어로 (§8 K-Pop) |
| 스위치업 | `kpop_switchup` | | `true`/`false` | K-Pop 랩 벌스·댄스 브레이크 구조 (§8) |

입력 JSON 예시:

```json
{
  "topic": "별빛 항해",
  "character": "루안",
  "language": "ko",
  "length": "standard",
  "version": "v5.5"
}
```

---

## 2. 버전 프로파일 (글자 수 제한은 버전마다 다르다)

초과분은 **경고 없이 조용히 잘린다.** 핵심은 앞에 배치한다.

| 버전 | Style 제한 | Lyrics 제한 | Title | 프롬프트 성격 |
|---|---:|---:|---:|---|
| v4 | **200자** | 3,000자 | 80자 | 단순 디스크립터 |
| v4.5 | 1,000자 | 5,000자 | 100자 | **대화형 서술문** ("A melancholic indie track with…") |
| v5 | 1,000자 | 5,000자 | 100자 | 간결한 디스크립터 5~8개 |
| v5.5 | 1,000자 | 5,000자 | 100자 | v5 + 파이프 큐, 비영어 발음 최상 |
| v6 | 1,000자 | 5,000자 | 100자 | **프로듀서 브리프** 서술, 태그 나열 무효 |

- 실전 유효 구간: Style 앞 200~800자. 1,000자를 다 채울 필요 없음.
- 버전 전환 시 옛 프롬프트 재사용 금지 — 디스크립터를 30~50% 덜어내고 다시 쓴다.
- v6 권장 설정: Variety 0, Style Influence 70~85%, Custom 모드 필수.

### 스타일 조립 순서 = 가중치 (front-loading)

Suno는 왼쪽부터 무겁게 읽는다. 고정 순서:

```
(sung in Korean) → Genre → Mood/Energy → Instruments → Vocals → Production → BPM
```

- 비영어 곡은 `sung in [language]`가 **첫 태그** (언어 드리프트 방지 1순위).
- 장르는 서브장르로 구체적으로 (`pop` ✗ → `synthpop`, `bedroom pop` ○). 장르는 최대 2개.
- 디스크립터 **4~7개가 sweet spot** (v5 기준 5~8개). 8개 이상은 희석·무시됨.
  카테고리 상한: Genre 1~2, Mood 1~2, Instruments 2~3, Vocal 1, Production 1~2, BPM 1.
- BPM은 숫자(`126 BPM`)로. 단, 하드 명령이 아니라 가이드이므로 범위로 생각할 것.
- 보컬 3층 구조: 음색(character: bright, raspy…) + 음역(tenor…) + 전달(delivery: belt, close-mic…).
  성별 고정은 Vocal Gender 토글 + Style 서술 + 반대 성별 Exclude의 3중 잠금.
- 프로덕션은 **소리 묘사**로: `plate reverb`, `punchy snare`, `warm analog saturation`,
  `deep sub-bass`, `wide polished mix`. 품질 판정어(`professional`, `mastered`, `high quality`, LUFS 수치)는 무효.

버전별 조립 예:

- **v5/v5.5 (디스크립터)**: `sung in Korean, heroic orchestral, epic, brass & choir, bright powerful tenor male vocal with powerful belt delivery, grand hall reverb with powerful brass, 126 BPM`
- **v4.5 (대화형)**: `Sung in Korean. A epic heroic orchestral track at 126 BPM, built around brass & choir, with bright powerful tenor male vocal…`
- **v6 (프로듀서 브리프)**: 동사로 악기의 역할과 에너지 변화를 서술한다.
  "Brass & choir carries the verse and opens up in the chorus; the rhythm stays light in the verses and hits full in the chorus. … Close-miked vocal clearly above the band. Complete every written lyric before a short outro and a clean final stop."
  브리프 6요소: ① 장르·템포·느낌 ② 악기 역할(동사) ③ 에너지 변화 ④ 가수 전달(벌스 vs 코러스) ⑤ 보컬 배치 ⑥ 끝맺음.

---

## 3. 가사 구조 표준

구조 태그는 **Lyrics 박스**에, 한 줄에 하나, 앞뒤 빈 줄. Style 박스에 넣지 않는다.
괄호 `( )`는 지시가 아니라 **불러지는 백킹보컬·애드립**이다.

표준 (`length: standard`):

```
[Intro] → [Verse 1] → [Pre-Chorus] → [Chorus] → [Verse 2] → [Bridge] → [Final Chorus] → [Outro]
```

| 길이 | 구조 |
|---|---|
| short | Intro → Verse 1 → Chorus → Bridge → Final Chorus → Outro |
| standard | Intro → Verse 1 → Pre-Chorus → Chorus → Verse 2 → Bridge → Final Chorus → Outro |
| long | standard + Verse 2 뒤 Chorus 추가 |

섹션별 역할·분량:

| 섹션 | 역할 | 줄 수 | 팁 |
|---|---|---:|---|
| [Intro] | 분위기 제시 | 1 | 악기 진입 큐와 함께 |
| [Verse 1] | 이야기 시작 | 4 | 낮고 타이트하게 |
| [Pre-Chorus] | 긴장 상승 | 2 | 코러스로 빌드업 |
| [Chorus] | 핵심 훅 | 4 + 백킹 `( )` | **전 구간 전문 동일 반복** (`[Chorus x2]` 약어 금지) |
| [Verse 2] | 이야기 전개 | 4 | Verse 1과 다른 내용 |
| [Bridge] | 전환·감정 변화 | 2 | 새 질감 (예: 피아노만) |
| [Final Chorus] | 최대 고조 | 4 + 백킹 | Chorus와 동일 본문 |
| [Outro] | 마무리 | 2 | 훅 재등장 |
| [End \| clean ending] | 종료 보장 | — | v5.5/v6에서 마지막 줄 (마지막 가사 잘림 방지) |

가사 작성 규칙:

- 한 줄 **6~12음절** (벌스 7~9, 코러스 10~12). 전체 200~350단어 권장.
- 숫자·약어는 소리대로: `2026` → `twenty twenty-six`, `AI` → `A-I`.
- 같은 단어는 모든 반복에서 같은 철자로. ALL CAPS는 외침, 모음 늘리기(`Loooove`)는 서스테인.
- 파이프 큐 (v5.5~v6): `[Chorus | full voice, hook up front]`, `[Bridge | stripped back, piano only]`처럼
  섹션 헤더에 수행 지시를 붙이는 것이 가장 효과적. 섹션당 큐 1~2개.
- 인스트루멘털 곡: 구조 태그는 유지하되 본문은 `*주제 선율 전개*` 같은 연주 큐로 쓰고,
  Suno Instrumental 토글 + Exclude `vocals, singing, humming`을 함께 쓴다.

---

## 4. 효과 태그 사전

도구 내장 사전 (`suno_optimizer.py tags`로 조회). 사전 밖 태그는 검수에서 걸러진다.

### 장르별 (핵심 효과 태그)

| 장르 | 효과 태그 | BPM |
|---|---|---|
| k-pop | catchy hook, dance beat, layered harmonies | 120~140 |
| j-pop | catchy melody, sparkling piano | 125~150 |
| pop | catchy hook, sing-along chorus | 100~125 |
| dance pop | dance beat, catchy hook | 118~132 |
| ballad | emotional piano, strings swell | 60~80 |
| rock | electric guitar riff, driving drums | 120~145 |
| metal | heavy riffs, double-kick drums | 140~170 |
| anime opening | uplifting melody, soaring strings | 145~170 |
| orchestral | orchestral strings, cinematic build | 95~125 |
| heroic orchestral | epic brass, choir harmonies | 112~140 |
| cinematic | cinematic strings, emotional build | 90~120 |
| edm | synth drop, four-on-the-floor beat | 124~140 |
| synthwave | retro arpeggio, neon atmosphere | 110~130 |
| chiptune | 8-bit arpeggio, playful energy | 128~150 |
| lofi | warm piano chords, vinyl texture | 70~90 |
| jazz | walking bass, brush drums | 90~120 |
| folk | fingerstyle guitar, gentle harmonies | 90~115 |
| acoustic pop | gentle strumming, warm harmonies | 92~115 |
| hip-hop | rhythmic rap verses, deep bass | 85~100 |
| r&b | smooth groove, soulful harmonies | 80~100 |
| ambient | spacious pads, gentle textures | 60~80 |
| korean trot | emotional vibrato, nostalgic melody | 95~110 |

### 분위기별

| 분위기 | 효과 태그 | 보컬 전달 |
|---|---|---|
| upbeat | bright energy, feel-good groove | bright soaring delivery |
| dreamy | dreamy atmosphere, soft glow | soft breathy delivery |
| melancholic | emotional depth, bittersweet tone | intimate close-mic delivery |
| hopeful | uplifting lift, warm glow | uplifting delivery |
| energetic | driving rhythm, bold energy | soaring chorus delivery |
| calm | gentle flow, peaceful mood | gentle close-mic delivery |
| romantic | tender emotion, sweet harmonies | tender delivery |
| adventurous | adventure spirit, soaring melody | soaring chorus delivery |
| nostalgic | nostalgic warmth, retro glow | wistful delivery |
| dark | dark atmosphere, tense mood | haunting delivery |
| epic | grand scale, soaring climax | powerful belt delivery |
| warm | warm embrace, cozy feeling | warm tender delivery |
| bright | sparkling tone, sunny melody | bright clear delivery |
| cute | playful charm, bouncy rhythm | playful sweet delivery |
| intense | powerful impact, bold energy | powerful belt delivery |

### 프로덕션 문구 (소리 묘사만)

`wide polished mix with plate reverb` · `punchy snare with tight dry kick` ·
`warm analog saturation with tape delay` · `deep sub-bass with sidechain compression` ·
`spacious hall reverb with wide stereo image` · `crisp transients with bright top end` ·
`close-miked vocal above the band` · `raw live feel with natural dynamics` ·
`minimalist arrangement with room reverb` · `vinyl crackle with warm saturation` ·
`glossy maximalist production with punchy snare` · `dynamic quiet-to-heavy transitions`

### 가사 메타태그

구조: `[Intro] [Verse 1] [Verse 2] [Verse 3] [Pre-Chorus] [Chorus] [Post-Chorus] [Bridge] [Final Chorus] [Outro] [Instrumental] [End | clean ending]`
연주: `[Guitar Solo] [Piano Solo]` (악기 + 짧은 캐릭터, 아래 빈 줄)
백킹보컬은 괄호로: `(oohs and aahs)`, `(함께 가자)`

---

## 5. 부정 프롬프트 — Exclude Styles

부정은 전용 **Exclude Styles** 필드에. Style 안의 `no drums`는 v6에서 역효과 (모든 단어를 "포함"으로 읽음).

규칙:

- 평문으로, `no` 없이: `autotune` ○ / `no autotune` ✗
- **1~5개** (2~3개 권장). 많을수록 희석됨.
- Style이 요구하는 것을 제외하지 않는다 (모순). 장르의 정체성(lo-fi 헤이즈 등)도 제외하지 않는다.
- Exclude는 하드 밴이 아니라 확률 이동 — 강한 긍정 태그로 뒷받침한다.

자동 구성 우선순위: ① `extra_tags`의 부정 태그 이동 ② 사용자 `avoid` ③ 바이블 금지 요소
④ 성별 잠금(반대 성별 보컬) / 인스트루멘털 차단(`vocals, singing, humming`) ⑤ 장르 드리프트 가드.

목표별 복사 라인:

- 인스트루멘털: `vocals, singing, humming, spoken word`
- 오토튠 제거: `autotune, vocal pitch correction effect, robotic vocals`
- 어쿠스틱 유지: `electric guitar, synths, electronic drums, 808s`
- 깔끔한 믹스: `bitcrushed distortion, muddy low end, harsh cymbals, heavy reverb`

---

## 6. 언어별 규칙

### 한국어

- **한글 원문**으로 쓴다. 전체 로마자 변환은 오히려 나빠진다.
- Style 첫 태그 `sung in Korean`. 영어 드리프트가 심하면 `All lyrics in Korean, no English` 잠금 문장 추가.
- 계속 틀리는 단어만 음절 하이픈 교정: `사랑해` → `Sa-rang-hae` (`pronunciation_fixes`).
- 받침(종성)은 쉽게 떨어진다 — 여유가 있으면 종성을 별도 비트로. ㅓ 모음은 뭉개지기 쉬우니 주의.
- 발음은 실행 간 랜덤성이 크므로 곡당 4~6테이크 생성. 단어 하나만 틀리면 Replace Section으로 교체.

### 일본어

- 가나/한자 혼합 원문. 촉음(っ)과 장음 붕괴 주의 — 늘인 모음은 두 번 써서 길이 확보.

### 영어

- 언어 태그 불필요 (기본값). 숫자·약어는 소리대로 풀어 쓴다.

---

## 7. 캐릭터 바이블 연동

`character`를 지정하면 `theme-identity/bibles.json`의 사운드 바이블이 자동 적용된다.

| 바이블 항목 | 적용 방식 |
|---|---|
| 장르 | 입력 장르가 없을 때 바이블 장르 사용 |
| 모티프 악기 | Instruments 슬롯에 고정 (토너먼트에서도 `fixed`) |
| 음색 키워드 + 음역 | 보컬 디스크립터에 반영 (예: `bright powerful tenor male vocal …`) |
| BPM 범위 | 범위 중앙값 사용, 범위 밖 입력은 클램프 + 경고 |
| 금지 요소 | Style에서 제거하고 Exclude Styles로 이동 |

없는 캐릭터를 지정하면 등록 목록과 함께 오류(종료 2)로 거부한다.
새 캐릭터는 `theme_identity.py bible add`로 먼저 등록한다.

---

## 8. K-Pop 특화

K-Pop 구조 (`genre: k-pop`, standard 이상):

```
[Intro] → [Verse 1] → [Pre-Chorus] → [Chorus] → [Post-Chorus] → [Verse 2] → [Pre-Chorus] → [Chorus] → [Bridge] → [Final Chorus] → [Outro]
```

- **스위치업** (`kpop_switchup: true`): 두 번째 코러스 뒤에 `[Verse 3]` 랩 벌스와
  `[Instrumental]` 댄스 브레이크를 삽입. 섹션별 장르 전환은 파이프 큐로 지시한다
  (`[Verse 3 | rap verse, rhythmic flow]`, `[Instrumental | dance break, heavy beat]`).
  Style에는 `glossy maximalist production` 계열 프로덕션이 붙는다.
- **그룹보컬**: `vocal: group` → `layered group vocals with gang harmonies`.
  Post-Chorus에는 챈트 훅 + 백킹 괄호 라인을 넣는다.
- **한·영 코드스위칭** (`code_switching: true`): 한국어 벌스 + 영어 코러스 훅으로 섹션을 분리한다.
  영어 훅과 한국어 벌스를 같은 섹션에 섞지 않는다.
- 댄스 곡 BPM 120~140. 컨셉 키워드(`girl crush`, `cute concept`)는 `extra_tags`로 추가 가능.

---

## 9. 실패 4대 패턴과 검수 체크리스트

실패의 90%는 네 가지다. `check` 명령이 전부 검사한다.

| # | 실패 패턴 | 검수 코드 | 회피법 |
|---|---|---|---|
| 1 | 모순 쌓기 | `STYLE_CONFLICT`, `CONTRADICTION` | 소닉 월드 하나 선택. 주 무드 1개 |
| 2 | 태그 과부하 | `TAG_OVERLOAD` | 디스크립터 4~7개 |
| 3 | 보컬 지시 누락 | `VOCAL_MISSING` | 보컬/인스트루멘털 항상 명시 |
| 4 | 추상적 형용사 | `ABSTRACT_WORD`, `QUALITY_WORD` | 소리 디스크립터로 교체 |

제출 전 체크리스트:

- [ ] 버전 프로파일 확인 (글자 수 제한: v4 Style 200자)
- [ ] Style 순서: (언어) → Genre → Mood → Instruments → Vocals → Production → BPM
- [ ] 디스크립터 4~7개, 장르 최대 2개
- [ ] 모순 없음 (calm+aggressive, ballad+fast, acoustic+edm …)
- [ ] 보컬 지시 있음 (성별·음색·전달), 인스트루멘털이면 토글+Exclude
- [ ] 비영어 곡: `sung in [language]` 첫 태그, 원문 스크립트 가사
- [ ] 구조 태그는 Lyrics에만, 자기 줄 + 빈 줄, 코러스 전문 반복
- [ ] 괄호는 백킹보컬만, 지시는 대괄호/파이프 큐
- [ ] 부정은 Exclude Styles에 평문 1~5개, Style과 모순 없음
- [ ] 실존 아티스트명 없음 (sub-genre+era+region으로 분해)
- [ ] 품질 판정어 없음, 프로덕션은 소리 묘사로
- [ ] 한 줄 6~12음절, 전체 200~350단어
- [ ] `suno_optimizer.py check` PASS (ERROR 0)
- [ ] 같은 프롬프트로 3회 생성해 선택, 한 번에 한 재료만 바꿔 실험

---

## 10. 워크플로

```bash
cd ~/workspace/crew-tools/music/suno-optimizer

# 1) 빌드: 입력 -> Style + 가사 골격 + Exclude
python3 suno_optimizer.py build input.json --out-dir samples/luan

# 2) 검수: suno_checker + 린터 (실패 4대 패턴 포함)
python3 suno_optimizer.py check samples/luan/build.json

# 3) 변형 실험: 토너먼트 연동 변형 생성 -> 블라인드 투표
python3 suno_optimizer.py variants input.json -n 12 --seed 42 -o samples/variants.json
python3 ../prompt-tournament/tournament.py page samples/variants.json -o vote.html

# 4) 우승 프롬프트를 build로 재조립해 버전 프로파일·Exclude 적용 후 Suno 제출
# 5) 완성 곡은 music_archive.py에 등록, 캐릭터 곡은 theme_identity.py로 바이블 대조
```

Suno에는 공식 API가 없어 음원 생성·제출은 사용자가 Suno Custom 모드에
Style / Lyrics / Exclude Styles를 붙여넣어 수행한다.

## Exclude 필드가 없을 때 (긍정 치환)

Exclude Styles 필드가 없는 플랜·버전에서는 부정 표현을 Style에 넣지 말고, 제외하고 싶은 요소의
긍정 반대말로 공간을 채운다. 옵티마이저의 `--no-exclude` 모드가 자동으로 치환한다.
