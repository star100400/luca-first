# Suno 최고 활용법 연구 — 2025~2026 모범 사례

> 조사일: 2026-12-16 · 조사자: 리오(탐색 요원) · 목적: Suno Optimizer 도구 설계 근거
> 기준 모델: v4 / v4.5 / v5 / v5.5 (2026-03) / v6 (2026-09-09 출시)까지 반영

---

## 0. 한눈 요약 — 핵심 발견 10개

1. **글자 수 제한이 버전마다 다르다.** v4는 Style 200자·Lyrics 3,000자, v4.5/v5/v5.5/v6는 Style 1,000자·Lyrics 5,000자다. 초과분은 경고 없이 잘린다. 실전 권장치는 Style 200~800자, 핵심 태그는 앞쪽에 배치.  
   출처: https://unfilteredai.medium.com/suno-ai-prompts-the-v5-5-list-most-guides-get-wrong-d83e69efac9e , https://github.com/melbazpeach-source/2suno-band-manager/blob/HEAD/src/skills/suno-agent-band-manager/references/SUNO-REFERENCE.md

2. **태그 순서가 가중치다 (front-loading).** Suno는 왼쪽부터 무겁게 읽는다. 권장 순서: Genre → Mood/Energy → Instruments → Vocals → Production → BPM. 장르를 맨 앞에 두는 것이 가장 중요.  
   출처: https://dev.to/shaizadok/the-science-behind-perfect-suno-prompts-347c , https://unfilteredai.medium.com/suno-ai-prompts-the-v5-5-list-most-guides-get-wrong-d83e69efac9e

3. **디스크립터 sweet spot은 4~7개 (v5 기준 5~8개).** 4개 미만은 평범해지고, 8개 이상은 prompt fatigue로 희석·무시된다. 카테고리별 상한: Genre 1~2, Mood 1~2, Instruments 2~3, Vocal 1, Production 1~2.  
   출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://dev.to/shaizadok/the-science-behind-perfect-suno-prompts-347c

4. **v6은 태그 나열이 아니라 "프로듀서 브리프"로 써야 한다.** 동사로 악기의 역할과 에너지 변화를 서술하라. 예: "drums stay quiet in the verse and hit full in the chorus". 태그 클라우드 방식은 v6에서 깨진다.  
   출처: https://soundkey.io/blog/suno-v6-prompting-guide , https://replayedstudio.com/blog/suno-v6-prompts/

5. **구조 태그는 Lyrics 박스, 스타일 디스크립터는 Style 박스.** `[Verse] [Chorus]`를 Style에 넣으면 안 된다. 브래킷 태그는 한 줄에 하나, 앞뒤 빈 줄. 괄호 `( )`는 백킹보컬·애드립처럼 "불러지는" 내용이다.  
   출처: https://paddystudio.com/blog/suno-meta-tags-list/ , https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/

6. **부정 프롬프트는 전용 Exclude Styles 필드에.** v5까지는 Style 안에 `no drums`가 통했지만, v6는 Style의 모든 단어를 "포함"으로 읽어 역효과가 난다. Exclude에는 `no` 없이 평문으로 1~5개만.  
   출처: https://music2prompt.app/blog/suno-exclude-styles/ , https://lyriff.com/suno-exclude-styles , https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/HEAD/reference/suno/best-practices.md

7. **비영어 보컬은 원문 스크립트 + 언어 명시가 정석.** 한국어는 한글, 일본어는 가나/한자 혼합. Style에 `singing in Korean`을 넣고, 발음이 계속 틀리는 단어만 음절 하이픈(`Sa-rang-hae`)으로 교정. 전체를 로마자로 바꾸면 오히려 나빠진다.  
   출처: https://aitoolsguidebook.com/en/articles/suno-vocal-language/ , https://acetaggen.com/blog/world-music-playbook-suno-regional-genres-instruments

8. **실패의 90%는 4가지: 모순 쌓기, 태그 과부하, 보컬 지시 누락, 추상적 디스크립터.** "calm + aggressive + lo-fi + heavy metal" 같은 모순, 9개 초과 태그, 보컬/인스트루멘털 미지정, "beautiful epic" 같은 소리 없는 형용사가 주범.  
   출처: https://alex-hustler.medium.com/i-fixed-50-broken-suno-ai-prompts-these-4-mistakes-appear-in-all-of-them-f3adb09f9bd9 , https://freesongwritingtools.com/blog/why-suno-ignores-your-prompt/

9. **믹싱 태그는 "품질 판정어"가 아니라 "소리 묘사"로.** Featured 곡 분석에서 `professional/high quality/mastered/LUFS`는 효과가 없고, `warm analog saturation, punchy snare, plate reverb, deep sub-bass, wide polished mix` 같은 구체적 질감·배치어가 통한다.  
   출처: https://undetectr.com/blog/suno-v6-mastering-prompts , https://mixlens.studio/guides/suno

10. **버전마다 프롬프트 성격이 다르다 — 옛 프롬프트 재사용 금지.** Suno CTO의 1순위 조언: v4/v4.5 프롬프트를 v5에 그대로 돌리지 마라. v4.5는 대화형 서술, v5는 간결한 디스크립터, v6은 프로듀서 브리프를 선호한다.  
    출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison

---

## 1. 스타일 프롬프트 구조와 글자 수 제한

### 1.1 필드별 제한

| 필드 | v4 | v4.5 / v5 / v5.5 / v6 | 비고 |
|---|---|---|---|
| Style of Music | ~200자 (하드 리밋, 조용히 잘림) | 1,000자 | 실전 유효 구간은 앞 200~800자 |
| Lyrics | 3,000자 | 5,000자 | 권장 가사 분량 200~350단어 (힙합 최대 500) |
| Title | 80자 | 100자 | |
| Exclude Styles | — | 1,000자 (Pro/Premier) | 짧을수록 좋음 |

- 커뮤니티 프롬프트 감사(251개): 중앙값 약 220자 — 1,000자를 다 채울 필요가 없다. SONIQ 가이드는 800자 이하 권장.  
  출처: https://replayedstudio.com/blog/suno-v6-prompts/ , https://sessionsheet.com/blog/suno-v6-prompt-guide
- 일부 가이드는 "실효 약 350자(메인 프롬프트), Style 약 120자"라는 보수적 수치를 제시한다. 공통 결론은 동일: **중요한 것을 앞에**.  
  출처: https://raagengine.com/suno-v4-vs-v5/

### 1.2 태그 순서 (front-loading 가중치)

Suno 토크나이저는 앞쪽 토큰에 더 큰 가중치를 준다. 제안 가중치 모델: `Weight = 2 / (1 + position)`.

권장 순서 (여러 가이드 공통):

```
1. Genre + Subgenre (+ Era)     ← 가장 무거움. "pop"이 아니라 "synthpop", "bedroom pop"
2. Tempo (BPM 숫자)             ← "92 BPM" > "mid-tempo"
3. Core Instruments 3~5개       ← "fingerstyle acoustic guitar" > "guitar"
4. Vocal character              ← 성별·음역·질감·전달 방식. 보컬이 중요하면 2순위로 올려라
5. Mood + Era                   ← "melancholic, nostalgic, 2010s indie production"
6. Production notes             ← "analog warmth, spacious reverb on vocals, dry drums"
```

- 출처: https://replayedstudio.com/blog/suno-v6-prompts/ , https://dev.to/shaizadok/the-science-behind-perfect-suno-prompts-347c , https://unfilteredai.medium.com/suno-ai-prompts-the-v5-5-list-most-guides-get-wrong-d83e69efac9e

대안 공식들:

- **Quick Start (v5)**: `[genre], [subgenre], [instruments], [mood], [tempo], [vocal description]`  
  출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md
- **Four-Part Anatomy (v5)**: ① Genre+Era+Influences ② Tempo/BPM+Key ③ Instrumentation & Arrangement ④ Production & Mix Notes  
  출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md
- **GMITEV-R 7요소**: Genre + Mood + Instruments + Tempo/Texture + Era + Vocals + Reference  
  출처: https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026
- **7-ingredient recipe (v5.5)**: sub-genre, era reference, BPM, mood 2~3개, lead/rhythm/bass/drums 역할별 악기, production, vocals  
  출처: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/
- **v6 Six-part formula**: ① Genre·tempo·feel ② 악기 2~3개에 역할(동사) ③ 에너지 변화 ④ 가수(벌스 vs 코러스 전달 차이) ⑤ 보컬 위치(믹스) ⑥ 곡의 끝맺음  
  출처: https://soundkey.io/blog/suno-v6-prompting-guide

### 1.3 조합법 규칙

- **장르는 최대 2개.** 주 장르 1 + 융합 파트너 최대 1. 3개 이상은 mush가 된다.  
  출처: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/ , https://www.genprompt.site/learn/suno-prompt-mistakes
- **악기는 역할로 지정**: `lead: Rhodes piano; bass: upright; drums: brushed kit` 처럼 역할 라벨을 붙이면 정밀도가 오른다.  
  출처: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/
- **동사를 써라 (v6)**: 나열이 아니라 "fingerpicked guitar carries the verse"처럼 악기가 무엇을 하는지 서술.  
  출처: https://soundkey.io/blog/suno-v6-prompting-guide
- **아티스트 이름은 쓰지 마라.** Suno가 고유명사를 필터링한다. 대신 sub-genre + era + region 디스크립터로 분해하라. (v5에서는 아티스트 참조의 끌림이 강해졌다는 보고도 있으나, 공식 필터링 리스크 때문에 분해 방식이 안전하다.)  
  출처: https://www.genprompt.site/learn/suno-prompt-mistakes , https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026
- **한 번에 한 재료만 바꿔라.** 생성 간 변수 1개만 변경해야 무엇이 효과를 냈는지 배울 수 있다.  
  출처: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/
- **같은 프롬프트로 3회 생성하라.** 온도 샘플링 때문에 매 생성이 다르다. 프로들은 첫 생성을 바로 쓰지 않는다.  
  출처: https://alex-hustler.medium.com/i-fixed-50-broken-suno-ai-prompts-these-4-mistakes-appear-in-all-of-them-f3adb09f9bd9
- **BPM은 대략적 가이드다.** "90 BPM"을 하드 명령으로 기대하지 마라. 커뮤니티 측정상 출력 가중치 약 3%. 범위로 쓰고 실제 출력은 측정 도구로 확인. 단, 댄스 장르에서는 BPM 명시가 여전히 중요하다.  
  출처: https://freesongwritingtools.com/blog/why-suno-ignores-your-prompt/ , https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026

### 1.4 복사 템플릿

v5/v5.5 스타일 (콤마 디스크립터):

```
[sub-genre], [era reference], [BPM] BPM, [mood 2-3],
lead: [x], rhythm: [y], bass: [z], drums: [style],
production: [style], vocals: [voice type, delivery]
```
출처: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/

v6 스타일 (프로듀서 브리프):

```
Upbeat indie pop, around 118 BPM, driving night-drive feel.
A shimmering clean electric guitar plays a bright repeating riff;
steady pulsing synth bass; live drums, light in the verses, full
with open hi-hats in the chorus. Bright female vocal, slightly
breathy, close and conversational in the verses, soaring in the
chorus, harmonies on the hook only. Close-miked vocal clearly
above the band, crisp transients. Complete every written lyric
before a short instrumental outro and final hard stop.
```
출처: https://soundkey.io/blog/suno-v6-prompting-guide

---

## 2. 가사 구조 태그와 메타 태그

### 2.1 배치 원칙

- **구조·퍼포먼스 태그 → Lyrics 박스**, 대괄호 `[ ]`, 한 줄에 하나, 앞뒤 빈 줄.
- **장르·무드·악기·템포 → Style 박스**, 콤마 구분 평문. `[Verse]`를 Style에 넣지 마라.
- **괄호 `( )`는 지시가 아니라 불러지는 내용** — 백킹보컬, 에코, 애드립. 지시를 괄호에 넣으면 Suno가 노래해버린다.
- 태그는 스위치가 아니라 힌트(가중 신호)다. 섹션당 1~2개 큐가 최적, 5개 쌓으면 각각이 무시된다.
- 브래킷 지시는 Style의 같은 지시보다 편곡 제어에서 약 10배 강력하다 (Lyrics가 로컬 오버라이드).

출처: https://paddystudio.com/blog/suno-meta-tags-list/ , https://dev.to/shaizadok/the-science-behind-perfect-suno-prompts-347c , https://www.scribd.com/document/1026879866/Suno-Prompting-Guide

### 2.2 구조 태그 목록

```
[Intro] [Verse] [Verse 1] [Verse 2] [Pre-Chorus] [Chorus] [Post-Chorus]
[Bridge] [Refrain] [Hook] [Breakdown] [Drop] [Interlude] [Outro] [End]
[Final Chorus] [Instrumental] [Instrumental Break] [Build] [Break]
```

기본 뼈대: `[Intro] → [Verse] → [Pre-Chorus] → [Chorus] → [Verse 2] → [Chorus] → [Bridge] → [Final Chorus] → [Outro] → [End]`

- `[Hook]`은 힙합/트랩/드릴에서 `[Chorus]` 대신 쓴다.
- `[Chorus x2]`, `[Repeat Chorus]` 같은 반복 약어는 v6에서 도박이다 — **반복 코러스는 전문을 다시 붙여넣어라.**
- 마지막 줄은 `[End | clean ending]` 같은 종료 태그로 끝내라. 마지막 가사가 잘리는 것을 막는다.
- **파이프 큐 (v5.5~v6)**: `[Chorus | full voice, hook up front]`, `[Bridge | whispered, piano only]`처럼 섹션 헤더에 수행 지시를 붙이는 것이 가장 효과적이다. 큐는 Style에도 한 번 더 말해주면(두 번 말하기) 더 잘 먹는다.
- **바 카운트 타게팅 (v5+)**: `[INTRO 4] [VERSE 1 8] [CHORUS 8] [OUTRO 4]` — 근사치로 동작.

출처: https://paddystudio.com/blog/suno-meta-tags-list/ , https://sessionsheet.com/blog/suno-v6-meta-tags , https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://sessionsheet.com/blog/suno-v6-prompt-guide

### 2.3 보컬 메타 태그

```
[Male Vocal] [Female Vocal] [Duet] [Spoken Word] [Whispered] [Belting]
[Soft Vocal] [Aggressive Vocal] [Falsetto] [Harmonies] [Choir]
[Call and Response] [Ad-lib] [Rap] [Singer A, female] [Both]
(backing vocals) (oohs and aahs) (echo)
```

- 듀엣/다중 가수: `[Singer A, female]`처럼 가수 태그를 자기 줄에 놓고 가사를 이어라.
- `[Vocal Style: Whisper/Raspy/Falsetto/Belt/Rap]` 콜론 문법도 v5에서 동작.
- 감정 수식 섹션 태그 (v5): `[angry verse]`, `[sad verse]` 등.
- ALL CAPS는 외침/강조, `Loooove`처럼 모음을 늘리면 서스테인, 하이픈 `lo-ove`도 서스테인. 쉼표=쉼, 말줄임표=트레일링.

출처: https://paddystudio.com/blog/suno-meta-tags-list/ , https://raw.githubusercontent.com/schwepps/skills/main/suno-music-creator/references/metatags.md , https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md

### 2.4 악기·다이내믹 태그

```
[Guitar Solo, energetic distorted bends] [Piano Solo] [Saxophone Solo]
[Synth Lead] [Drum Break] [Bass Drop] [Instrumental Break] [Acappella]
[Build Up] [Climax] [Fade Out] [Tempo Up] [Half-Time] [Key Change]
[Big Finish] [Soft Ending] [Beat Switch]
```

- 솔로 태그는 악기 + 짧은 캐릭터를 붙이고 아래에 빈 줄을 남겨라.
- v6에서는 `[Saxophone solo]` 단독보다 `[Bridge | saxophone solo, drums half-time]`처럼 섹션 큐로 붙이는 편이 안정적.
- 인라인 큐는 최대 4개까지, 짧게: `[beat stops]` 등.
- 효과음 태그: `[laughter] [screaming] [whisper] [echo] [crowd] [applause]` — 줄 중간에 넣을 때 가장 잘 동작. 환경음(rain, wind)은 Lyrics와 Style 양쪽에 반복하면 인식이 강해진다.

출처: https://paddystudio.com/blog/suno-meta-tags-list/ , https://sessionsheet.com/blog/suno-v6-meta-tags , https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md

### 2.5 가사 작성 규칙

- **음절 수**: 한 줄 6~12음절이 보컬 정렬 최적. 벌스 7~9, 코러스 10~12.
- **분량**: 200~350단어. 너무 길면 Suno가 서두르고 섹션을 건너뛴다. 벌스 2 + 코러스 + 브릿지가 sweet spot.
- **가사 변형 방지**: 프롬프트 맨 위에 `Do not change any words. Sing exactly as written.` 추가.
- **숫자·약어는 소리대로**: `2026` → `twenty twenty-six`, `AI` → `A-I`, `DJ` → `D-J`.
- **같은 단어는 모든 반복에서 같은 철자로.**

출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://skylooprecords.com/en/suno/pronunciation/ , https://raw.githubusercontent.com/schwepps/skills/main/suno-music-creator/references/metatags.md

### 2.6 복사 골격 (v6)

```
[Intro | filtered keys, kick enters on bar 5]
[Verse 1 | close and conversational]
...
[Pre-Chorus | rising, building into the hook]
[Chorus | full voice, hook up front]
...
[Verse 2 | close and conversational]
...
[Bridge | whispered, piano only]
...
[Final Chorus | full voice, biggest lift]
...
[Outro | short instrumental]
[End | clean ending]
```
출처: https://sessionsheet.com/blog/suno-v6-meta-tags

---

## 3. 보컬 지정, 언어별 발음, 부정 프롬프트

### 3.1 보컬 지정 — 3층 구조

신뢰할 수 있는 보컬 제어는 세 층을 쌓는 것이다:

1. **Character (질감)**: raspy, breathy, warm, gravelly
2. **Delivery (전달)**: intimate close-mic, powerful belt, conversational, detached
3. **Effect (선택)**: reverb-drenched, dry and close, layered harmonies

페르소나 예시:
- `Male tenor, warm, slightly raspy, indie rock delivery`
- `Female alto, sultry, breathy, R&B phrasing with subtle runs`
- `Male baritone, gravelly, introspective, folk storyteller`

섹션별 다이내믹: Verse=낮고 타이트, Pre-Chorus=상승, Chorus=높고 열린 서스테인+풀 비브라토, Bridge=새 질감.

보컬이 최우선이면 Style 맨 앞에 보컬 디스크립션을 앵커로 놓아라 (Top-Anchor). 성별 고정은 Vocal Gender 토글 + Style 서술 + 반대 성별 Exclude의 3중 잠금이 가장 확실하다.

출처: https://unfilteredai.medium.com/suno-ai-prompts-the-v5-5-list-most-guides-get-wrong-d83e69efac9e , https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://lyriff.com/suno-exclude-styles

### 3.2 언어별 발음 팁

**4개의 레버 (순서대로)**: ① 모델 버전 → ② 가사 스크립트 → ③ 억양 프롬프트 → ④ 재생성

1. **모델**: v5.5가 자음 조음과 비영어 발음에서 가장 좋다. 언어별로 v5/v4.5 A/B 테스트 가치 있음.
2. **스크립트**: 원문 스크립트로 써라 — 한국어 한글, 일본어 한자/히라가나 혼합, 중국어 한자. 맨 로마자는 거의 항상 더 나쁘다.
3. **프롬프트**: 구체적 서브장르 + 억양 명시. `Mandopop, native Beijing accent, clear tones, no English influence`. Style 첫 태그로 `sung in [language]`를 넣는 것이 언어 드리프트 방지의 1순위. `All lyrics in Korean, no English` 같은 잠금 문장도 유효.
4. **재생성**: 발음은 실행 간 랜덤성이 가장 큰 속성이므로 곡당 4~6테이크 생성.

언어 티어 (2026-06, v5.5): Strong = 영어, 스페인어, 포르투갈어, 프랑스어, 이탈리아어, 독일어, 일본어(가나 사용 시 향상) / Decent = 중국어(성조 드리프트 여전), 한국어, 인도네시아어, 타갈로그어.

출처: https://aitoolsguidebook.com/en/articles/suno-vocal-language/ , https://music2prompt.app/blog/suno-prompt-mistakes/

**한국어 특화**:
- v5는 한글 처리가 개선됐지만, 발음 제어가 필요할 땐 하이픈 로마자가 더 안정적이라는 보고도 있다: `Sa-rang-hae` (O) vs `Saranghae` (X). 실전 해법: **기본은 한글, 계속 틀리는 단어만 음절 하이픈/음성 철자로 교정.**
- 한·영 코드스위칭: 영어 훅과 한국어 벌스를 섹션으로 분리, `[Clear Vocals]`/`[High Fidelity Vocals]` 추가.
- 받침(종성)은 쉽게 떨어진다 — 멜로디에 여유가 있으면 종성을 별도 비트로 써라. ㅓ 모음은 뭉개지기 쉬우니 주의.
- 일본어: 촉음(っ)과 장음 붕괴 주의 — 늘인 모음은 두 번 써서 길이를 확보.
- 외국어 단어 1개가 틀리면 섹션 태그에 언어 큐(`[Bridge – Spanish]`)를 붙이는 실험도 가능하나 신뢰도는 낮다.
- 테이크가 좋고 단어 하나만 틀리면 Replace Section(유료)으로 그 부분만 교체.

출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://tech.ksmart.com.es/posts/ai-sound-03-multi-language-pronunciation-tricks/ , https://skylooprecords.com/en/suno/pronunciation/ , https://acetaggen.com/blog/world-music-playbook-suno-regional-genres-instruments

### 3.3 부정 프롬프트 (Exclude Styles)

**위치**: Custom/Advanced 모드 → Advanced Options → Exclude Styles (Pro/Premier). Style 박스 안에 `no ...`를 쓰는 방식은 v5까지 유효했으나 **v6에서는 역효과** (모든 단어를 포함으로 읽음).

**규칙**:
- 평문으로, `no` 없이: `autotune` (O), `no autotune` (X)
- 1~5개만 (2~3개 권장). 많을수록 희석된다.
- Style이 요구하는 것을 Exclude하지 마라 (`distorted 808` + Exclude `distortion` = 모순).
- 장르의 정체성은 제외하지 마라 (lo-fi의 헤이즈, phonk의 디스토션).
- Exclude는 하드 밴이 아니라 확률 이동이다. 강한 긍정 태그로 뒷받침하라.
- Style이 모호하면 Exclude부터 고치지 마라 — Style을 먼저 명확히.

**목표별 복사 라인**:
- 인스트루멘털: `vocals, singing, humming, spoken word` (+ Instrumental 토글 먼저)
- 오토튠 제거: `autotune, vocal pitch correction effect, robotic vocals`
- 어쿠스틱 유지: `electric guitar, synths, electronic drums, 808s`
- 깔끔한 믹스: `bitcrushed distortion, muddy low end, harsh cymbals, heavy reverb`
- 장르 드리프트 방지: 컨트리→팝 `pop sheen, trap hi-hats, EDM drops` / 록→메탈 `screamed vocals, growls, double-kick drums`
- 그룹보컬 과잉 억제: `group vocals, choir, gang vocals` (확률적 억제)

가장 많이 제외되는 용어 (395곡 분석): autotune 25.6%, acoustic guitar 20.8%, EDM·heavy metal 각 18%.

출처: https://lyriff.com/suno-exclude-styles , https://music2prompt.app/blog/suno-exclude-styles/ , https://www.mysoniq.com/blog/suno-negative-prompts , https://songsmith.studio/blog/suno-negative-prompts-guide , https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/HEAD/reference/suno/best-practices.md

---

## 4. 장르별 효과 태그

### 4.1 장르별 태그 세트

| 장르 | 핵심 태그 | 구조/특이점 |
|---|---|---|
| K-Pop | `K-pop` 명시 + `maximalist, glossy, dynamic shifts`, 컨셉 키워드(`girl crush`, `cute concept`), `mixed group vocals, layered harmonies, gang vocals` | Intro→V1→Pre→Chorus→Post-Chorus→V2→Pre→Chorus→Rap Verse→Bridge→Dance Break→Final Chorus(키 업)→Outro. 댄스 120~140 BPM |
| Hip-Hop/Rap | 서브장르 명시(boom bap, trap, lo-fi), `808s, sampled drums, crispy snares`, 플로우 서술 | `[Hook]` 사용, `[Ad-lib]`, `[Beat Switch]` |
| Electronic/EDM | 서브장르(house, techno, IDM, synthwave), 신스 타입(analog/digital/chiptune), BPM 필수 | `[Build Up] [Drop] [Breakdown] [Bass Drop]` |
| Folk/Acoustic | `fingerpicking, banjo, mandolin`, 템포·무드, 보컬 친밀도 | `[Soft Vocal] [Piano Solo] [Soft Ending]` |
| Rock/Metal | 서브장르(pop-punk, hardcore), 빠른 템포, 보컬(snotty, shouted, melodic) | `[Guitar Solo] [Drum Break] [Big Finish]` |
| Gospel/Anthem | `Choir, Harmonies, Call and Response` | `[Key Change]` |
| Korean Trot | `accordion, synthesizer, emotional vocal vibrato, nostalgic, 100 BPM, singing in Korean` | |
| Japanese Enka | `shamisen, shakuhachi, orchestral strings, emotional female vocals, vibrato, 75 BPM, singing in Japanese` | |

출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://paddystudio.com/blog/suno-meta-tags-list/ , https://acetaggen.com/blog/world-music-playbook-suno-regional-genres-instruments

### 4.2 K-Pop 스위치업 (곡 중간 장르 전환)

글로벌 Style만으로는 안 된다 — 섹션마다 장르 큐를 붙여라:

```
[Verse 1]
(Soft R&B groove, gentle piano)
...
[Chorus]
(Explosive EDM drop, heavy bass, full energy)
...
[Rap Verse]
(Aggressive trap flow, 808 bass)
...
[Bridge]
(Stripped-back ballad, solo piano)
```

Style에는 `genre-fluid, dynamic shifts, maximalist K-pop production`을 포함. `[Dance Break]`는 가사를 비우고 `(Instrumental, heavy beat)`.

출처: https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md

### 4.3 지역 장르 프레임워크

중동·인도 음악은 선법 용어가 정통 스케일과 오너멘테이션을 불러온다 (예: Hicaz makam). 지역 장르 + 지역 악기 + `singing in [언어]`의 3종 세트가 기본.

출처: https://acetaggen.com/blog/world-music-playbook-suno-regional-genres-instruments , https://music2prompt.app/blog/suno-exclude-styles/

---

## 5. 믹싱·마스터링 관련 태그

### 5.1 프롬프트로 되는 것 / 안 되는 것

- 프롬프트는 **믹스의 성격**을 만들고, 마스터는 **레벨**을 정한다. 서로의 일을 대신 못 한다.
- Featured V6 곡 95개 분석: 질감·무게 어휘(warm, analog, tape, saturation) 58개, 펀치·저역 44개, 다이내믹 40개, 보컬 배치 37개, mix/master 어휘는 15개뿐(그중 11개가 "polished" 한 단어).
- 효과 없음이 측정된 것: `professional`, `high quality`, `mastered`, LUFS 수치, `bass +12dB` 같은 수치 지시(역효과).
- Suno 자체 프롬프트 라이터가 넣는 표현: `wide polished mix`, `punchy modern drums`, `crisp modern mix`, `tight dry kick and snare`, `deep electronic sub-bass`, `dynamic quiet-to-heavy transitions`.

출처: https://undetectr.com/blog/suno-v6-mastering-prompts

### 5.2 효과 있는 믹스/프로덕션 어휘

```
리버브: hall reverb, room reverb, plate reverb, spring reverb, church reverb, dry (no reverb)
딜레이: slapback delay, ping pong delay, tape delay, rhythmic delay
디스토션: overdrive, fuzz, clean saturation, bitcrushing
모듈레이션: chorus, flanger, phaser, tremolo, leslie speaker
다이내믹: sidechain compression, heavy compression, full dynamic range
질감: vinyl crackle, tape hiss, glitch, stutter edits
프로덕션: raw production, polished production, lo-fi, modern, vintage,
          wall of sound, minimalist, live feel, bedroom production
스테레오: wide stereo image, mono compatible, center heavy
보컬 배치: close-miked vocal above the band, lead vocal upfront, intimate
```

배치어(placement)가 품질어(quality)보다 강하다. "좋은 믹스"가 아니라 "보컬이 밴드 위에, 드럼은 드라이하게"처럼 위치를 말하라.

출처: https://mixlens.studio/guides/suno , https://sessionsheet.com/blog/suno-v6-prompt-guide

### 5.3 후처리 (DAW) 기본값

프롬프트로 안 되는 최종 마스터링은 WAV로 받아 DAW에서:

- MP3가 아닌 WAV로 시작 (MP3는 이미 손실 압축).
- 하이패스 30~40Hz, 마스터 EQ는 1.5dB 이내.
- 보컬 컴프레션: threshold ≈ 평균 -18dB 기준 -16dB, ratio 3:1~4:1, attack 5~10ms, release 80~150ms, GR -3~-5dB.
- 마스터 글루: ratio 1.5:1~2:1, GR 1~2dB 최대 (더 세게 하면 펌핑).
- Suno 트랙은 리버브가 이미 구워져 있으니 후처리 리버브는 보컬/솔로에만 가볍게.
- 보컬과 밴드를 따로 EQ하려면 Stem 분리 (Suno 네이티브 Stems).

출처: https://suno-down.com/blog/daw-post-processing

---

## 6. 흔한 실패 패턴과 회피법

### 6.1 4대 실패 모드 (47~65개 실패 프롬프트 감사)

| # | 실패 | 증상 | 회피법 |
|---|---|---|---|
| 1 | **모순 쌓기** (최다, 31/47) | calm+aggressive, lo-fi+heavy metal 동시 지정 → 제네릭 mush | 소닉 월드 하나 선택. 주 무드 1개, 프로덕션 레퍼런스 1개 |
| 2 | **태그 과부하** | 9개 초과 태그 → 후반 태그 무시, 품질 저하 | 7~9개 상한. Genre 1 + Mood 1 + 악기 2~3 + 구조 1 + 보컬 1 + 시대 1 |
| 3 | **보컬 지시 누락** | 인스트루멘털 원했는데 보컬 등장 (또는 반대) | 2단계: Style에 `[Instrumental]`/보컬 명시 + Lyrics에도 `[Instrumental]` 명시. 보컬 성별 토글 활용 |
| 4 | **추상적 디스크립터** | "beautiful, epic, amazing" — 소리 정보 없음 | 소리 디스크립터로 교체: "warm Rhodes, brushed drums, tape saturation" |

출처: https://alex-hustler.medium.com/i-fixed-50-broken-suno-ai-prompts-these-4-mistakes-appear-in-all-of-them-f3adb09f9bd9

### 6.2 추가 실패 패턴

| 실패 | 회피법 |
|---|---|
| 언어 누락 → 영어 드리프트 | `sung in [language]`를 첫 태그로 |
| 장르가 너무 넓음 ("pop", "rock") | 서브장르 + 지역 명시 ("synthpop", "2000s pop-punk") |
| 템포/키 없음 | BPM 대역 + major/minor 추가 |
| 실존 아티스트 이름 | 필터링됨 → sub-genre+era+region으로 분해 |
| 장르 3개 이상 동시 요구 | 주 장르 1 + 융합 1까지 |
| 부정어를 Style에 작성 (v6) | Exclude Styles 필드로 이동 |
| 태그 순서 무작위 | Genre→Mood→Instruments→Vocals→Production→BPM 순서 고정 |
| 섹션 태그를 Style에 넣음 | 구조 태그는 Lyrics 박스로 |
| 지시를 괄호에 넣음 | 괄호는 불러짐 → 지시는 대괄호 |
| 반복 약어 `[Chorus x2]` | 코러스 전문 재붙여넣기 |
| 마지막 가사 잘림 | `[End]` 태그 + Style 마지막 문장에 엔딩 명시 |
| 태그를 같은 줄에 가사와 함께 | 태그는 자기 줄, 앞뒤 빈 줄 |
| 약한 무드 단어 ("happy/sad") | 구체적 감정 언어 ("yearning, resigned, bittersweet") |
| BPM 하드 명령 기대 | 범위로 쓰고 측정으로 확인 |
| 가사 400단어+ | 200~350단어로 트림 |
| 옛 버전 프롬프트 재사용 | 버전 전환 시 디스크립터 30~50% 감축 후 재작성 |
| Variety 슬라이더 >0 | 프롬프트를 그대로 지키려면 Variety 0, Style Influence 70~85% |

출처: https://music2prompt.app/blog/suno-prompt-mistakes/ , https://freesongwritingtools.com/blog/why-suno-ignores-your-prompt/ , https://www.genprompt.site/learn/suno-prompt-mistakes , https://sessionsheet.com/blog/suno-v6-prompt-guide , https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison

### 6.3 토큰 바이어스 주의

Suno 모델은 가사 생성/해석 시 특정 단어로 끌린다: Neon, Echo, Ghost, Silver, Shadow, Whisper, Crystal, Velvet. 가사를 자동 생성시킬 때 이 단어들의 과잉 반복을 경계하라.

출처: https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/HEAD/reference/suno/best-practices.md

---

## 7. 버전별 차이와 권장 설정

### 7.1 버전 타임라인

| 버전 | 출시 | 핵심 |
|---|---|---|
| v3.5 | 2024 여름 | 구조 개선, ~4분 |
| v4 | 2024-11 | 깨끗한 보컬, Extend/Cover/Persona/Remaster 도입. Style 200자 |
| v4.5 | 2025-05 | 최대 8분, 프롬프트 준수 대폭 향상, 대화형 Style 프롬프트, Creative Sliders. Style 1,000자·Lyrics 5,000자 |
| v4.5+ | 2025-07 | Add Vocals / Add Instrumental |
| v5 | 2025-09 | 최고 오디오 품질(48kHz 보고), 진짜 같은 보컬(숨·미세 타이밍), 부정 프롬프트 완전 지원, BPM·키 인식 향상, 10배 빠른 생성 |
| v5.5 | 2026-03 | 가장 표현력 있는 모델. Voices(보이스 클로닝), Custom Models, My Taste. 문법·제한은 v5와 동일 |
| v6 | 2026-09-09 | "리셋"급 변경. 태그 나열 무효, 프로듀서 브리프 방식. v6/v6-wild/v6-mini. Exclude 분리, Variety/Style Influence 슬라이더 |

출처: https://github.com/deliah0129/the-quiet-hours/blob/HEAD/the-quiet-hour/Suno%20User%20Guide.md , https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison , https://soundkey.io/blog/suno-v6-prompting-guide

### 7.2 버전별 프롬프트 성격

| 버전 | 선호 프롬프트 | 강점 | 약점/주의 |
|---|---|---|---|
| v3.5 | 복잡한 태그 나열에 강함 | 순종적 | 구식 오디오 |
| v4 | 단순 디스크립터, 200자 제한 | 직설적 | 제한 작음, 구조 드리프트 |
| v4.5 / v4.5-all | **대화형 서술문** ("A melancholic indie track with...") | 헤비 장르 최강(메탈/인더스트리얼), 8분, 장르 매시업 | v5보다 오디오 거침 |
| v5 | **간결한 디스크립터 5~8개**, 콜론 문법 `[Energy: High]` | 최고 음질, 보컬 정확도, 월드뮤직, 구조 준수, 부정 프롬프트 | 과잉 지시에 약함 — 덜어내라 |
| v5.5 | v5와 동일 + 미묘한 디스크립터 신뢰 가능 | 표현력, 다이내믹 레인지, 악기 분리 | Custom Model 사용 시 우선순위가 mood/production-first로 바뀜 |
| v6 | **프로듀서 브리프** (동사 서술, 에너지 변화, 보컬 배치, 엔딩 명시) | 리터럴한 준수, 전문적 결과 | 태그 클라우드·인라인 부정어 무효 |

출처: https://github.com/melbazpeach-source/2suno-band-manager/blob/HEAD/src/skills/suno-agent-band-manager/references/SUNO-REFERENCE.md , https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison , https://raagengine.com/suno-v4-vs-v5/

### 7.3 버전 선택 가이드

- 최고 음질 → v5 (또는 v6)
- 헤비메탈/인더스트리얼 → v4.5
- 가장 표현적인 보컬 → v5.5
- 무료 사용자 → v4.5-all (대화형 프롬프트로 작성)
- 긴 곡(프로그 메탈, 확장 EDM) → v4.5 (8분)

출처: https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison

### 7.4 마이그레이션 규칙

- **v4.5 → v5**: 디스크립터 30~50% 제거. 예: "Aggressive industrial metal with mechanical percussive patterns, distorted screaming vocals layered with clean harmonies, heavy synthesizer bass, glitchy digital textures, dark and menacing atmosphere, 145 BPM, compressed and loud" → "Industrial Metal, distorted vocals, heavy synth bass, dark menacing, 145 BPM"
- **v5 → v5.5**: 그대로 사용 가능. 미묘한 디스크립터를 조금 더 믿어도 된다.
- **v5.5 → v6**: 태그 나열을 브리프 문장으로 재작성. 부정어는 Exclude로 이동. 섹션 헤더에 파이프 큐 추가. Variety 0으로 설정해 프롬프트 재작성 방지.

출처: https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison , https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md , https://music2prompt.app/blog/suno-prompt-mistakes/

### 7.5 권장 설정 (슬라이더)

- **Variety 0**: Suno가 Style을 임의 재작성하지 못하게. 프롬프트를 정밀하게 짰을 때 필수. (v6)
- **Style Influence 70~85%**: 길고 상세한 프롬프트일 때 시작점으로.
- **Vocal Gender 토글**: 성별은 Exclude가 아니라 전용 토글로.
- **Custom Mode 필수**: Simple Mode는 재현 불가. 재현 가능한 결과는 Custom에서만.
- Style 박스의 magic wand(스타일 증강)는 스타터 태그를 풍부한 설명으로 확장해준다 — 초안용으로 유용.

출처: https://sessionsheet.com/blog/suno-v6-prompt-guide , https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/ , https://github.com/deliah0129/the-quiet-hours/blob/HEAD/the-quiet-hour/Suno%20User%20Guide.md

---

## 8. Optimizer 도구 설계 시사점 (리오 제안)

조사 결과를 도구 규칙으로 변환하면:

1. **버전 프로파일 분리**: v4(200자)/v4.5(대화형)/v5·v5.5(디스크립터 4~7개)/v6(브리프 문장) 4개 프로파일로 프롬프트를 생성·변환.
2. **자동 린터**: ① 글자 수 초과 경고 ② 태그 8개 초과 경고 ③ 모순 쌍 탐지(calm↔aggressive 등) ④ 장르 3개 이상 경고 ⑤ 아티스트 이름 탐지 ⑥ 추상 형용사 → 소리 디스크립터 제안 ⑦ 언어 태그 누락 경고.
3. **순서 정규화**: 입력 태그를 Genre→Mood→Instruments→Vocals→Production→BPM 순으로 재배열.
4. **Exclude 빌더**: 장르별 "Suno가 자꾸 붙이는 것" 사전 (synthwave→trap hi-hats 등), Style과의 모순 검사, 5개 상한.
5. **가사 검사**: 줄당 음절 6~12 검사, 구조 태그 배치 검사(자기 줄·빈 줄), 괄호 지시 탐지, 반복 약어 → 전문 전개, `[End]` 누락 경고, 숫자·약어 음성 철자 제안.
6. **한국어 발음 도우미**: 한글 기본 + 문제 단어만 하이픈 교정 워크플로, `singing in Korean` 자동 삽입, 코드스위칭 섹션 분리 제안.
7. **믹스 어휘 사전**: 품질 판정어 차단, 질감·배치어 추천 (plate reverb, punchy snare, wide polished mix 등).
8. **A/B 워크플로**: 한 번에 한 변수만 바꾸는 실험 로그, 동일 프롬프트 3테이크 생성 안내, 발음은 4~6테이크.

---

## 9. 출처 전체 목록

### 핵심 가이드
- Suno V5/V5.5 Best Practices (GitHub): https://github.com/jedliuai/suno-ai-music-skills/blob/HEAD/reference/suno/v5-best-practices.md
- Suno Platform Reference (모델 비교표): https://github.com/melbazpeach-source/2suno-band-manager/blob/HEAD/src/skills/suno-agent-band-manager/references/SUNO-REFERENCE.md
- Suno User Guide (버전 타임라인): https://github.com/deliah0129/the-quiet-hours/blob/HEAD/the-quiet-hour/Suno%20User%20Guide.md
- Suno Best Practices v6 (GitHub): https://github.com/bitwize-music-studio/claude-ai-music-skills/blob/HEAD/reference/suno/best-practices.md
- Suno Tags Reference v5.x: https://github.com/voletek/songwriting-kb/blob/HEAD/references/SUNO_TAGS_REFERENCE.md
- Meta-Tags Reference V5: https://raw.githubusercontent.com/schwepps/skills/main/suno-music-creator/references/metatags.md

### 프롬프트 작성법
- v6 프로듀서 브리프: https://soundkey.io/blog/suno-v6-prompting-guide
- v6 완전 가이드: https://replayedstudio.com/blog/suno-v6-prompts/
- v6 필드별 가이드: https://sessionsheet.com/blog/suno-v6-prompt-guide
- v5.5 프롬프트 작성법: https://aitoolsguidebook.com/en/articles/suno-prompt-writing-guide/
- 글자 수 제한 정정: https://unfilteredai.medium.com/suno-ai-prompts-the-v5-5-list-most-guides-get-wrong-d83e69efac9e
- 가중치 과학: https://dev.to/shaizadok/the-science-behind-perfect-suno-prompts-347c
- 7요소 공식: https://aiunfiltered.beehiiv.com/p/complete-list-of-prompts-styles-for-suno-ai-music-2026

### 메타 태그·구조
- 메타 태그 전체 목록: https://paddystudio.com/blog/suno-meta-tags-list/
- v6 메타 태그 변화: https://sessionsheet.com/blog/suno-v6-meta-tags
- Suno Prompting Guide (Scribd): https://www.scribd.com/document/1026879866/Suno-Prompting-Guide
- Lyric Formatting Mastery: https://github.com/kaneda-1/suno/blob/HEAD/pastebin.md

### 보컬·언어·부정 프롬프트
- 보컬 언어 제어: https://aitoolsguidebook.com/en/articles/suno-vocal-language/
- 월드뮤직·언어 제어: https://acetaggen.com/blog/world-music-playbook-suno-regional-genres-instruments
- 발음·언어 가이드: https://skylooprecords.com/en/suno/pronunciation/
- 음성 철자 트릭: https://tech.ksmart.com.es/posts/ai-sound-03-multi-language-pronunciation-tricks/
- Exclude 가이드 (SONIQ): https://www.mysoniq.com/blog/suno-negative-prompts
- Exclude 가이드 (SongSmith): https://songsmith.studio/blog/suno-negative-prompts-guide
- Exclude 가이드 (Lyriff): https://lyriff.com/suno-exclude-styles
- Exclude 용어 분석: https://music2prompt.app/blog/suno-exclude-styles/

### 실패 패턴·버전 비교·믹싱
- 4대 실수 감사: https://alex-hustler.medium.com/i-fixed-50-broken-suno-ai-prompts-these-4-mistakes-appear-in-all-of-them-f3adb09f9bd9
- 7가지 실수 (v6): https://music2prompt.app/blog/suno-prompt-mistakes/
- 프롬프트 실패 원인: https://freesongwritingtools.com/blog/why-suno-ignores-your-prompt/
- 7가지 실수 (v5.5): https://www.genprompt.site/learn/suno-prompt-mistakes
- 버전 비교: https://acetaggen.com/blog/suno-v5-vs-v4-complete-comparison
- v4 vs v5 비교: https://raagengine.com/suno-v4-vs-v5/
- 마스터링 프롬프트 분석: https://undetectr.com/blog/suno-v6-mastering-prompts
- 마스터링 가이드: https://mixlens.studio/guides/suno
- DAW 후처리: https://suno-down.com/blog/daw-post-processing
- JSON 프롬프트 구조 참고: https://forgejo.familytechlab.com/frank/Suno_Prompts/src/branch/master/JSunO.txt
