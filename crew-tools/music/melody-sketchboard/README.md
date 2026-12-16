# 가사-멜로디 윤곽 스케치보드 (Melody Sketchboard)

한국어 가사의 프로소디를 분석하고, 음절 단위 그리드에서 멜로디 윤곽을 그려
Suno 스타일 태그 제안과 가이드 MIDI로 내보내는 도구. Suno 사전 검수소
(`../suno_checker.py`)의 구조 태그 체계를 공유한다.

## 사용법

```bash
# 1) 가사 프로소디 분석 (음절 수·강세·행 길이·후렴 일관성)
python3 sketchboard.py analyze lyrics.txt
python3 sketchboard.py analyze lyrics.txt --json -o analysis.json

# 2) 멜로디 윤곽 HTML 에디터 생성 (기본 윤곽 JSON도 함께 저장)
python3 sketchboard.py editor lyrics.txt -o sketch.html --json-out sketch.json --tempo 112 --scale major

# 3) 윤곽 JSON -> 가이드 MIDI + Suno 태그 제안
python3 sketchboard.py export sketch.json --midi guide.mid --tags --tags-out tags.txt
```

에디터(`sketch.html`)는 브라우저에서 바로 열린다. 셀 클릭/드래그로 음높이 지정,
Alt+클릭·쉼표 모드로 쉼표, Tone.js(CDN)로 재생, 구간별 에너지 슬라이더와
곡선 드래그, JSON 내보내기/가져오기(파일·텍스트)를 지원한다.

## 프로소디 분석 규칙

- **음절 수**: 한글은 글자=음절(가–힣). 영어는 모음군 기반 간이 분리(말미 무음 e 처리:
  shine=1, hello=2, melody=3). 숫자는 덩어리당 1음절.
- **강세 추정** (0~1): 기본 0.35 + 어절 첫 음절 0.35 + 받침 있는 음절 0.15 + 행 끝 음절 0.25.
  패턴 표기: `S`(≥0.75) / `s`(≥0.5) / `w`.
- **행 길이 경고**: 18음절 초과 WARN, 26음절 초과 ERROR 수준, 3음절 미만 WARN(추임새 제외),
  구간 중앙값과 45% 이상 차이 나는 행은 `INCONSISTENT_LINE_LENGTH`.
- **후렴 일관성**: 후렴 구간들의 행별 음절 수 패턴 비교 (행 수 동일 + 행별 차이 ≤2면 일관).
- **구조 태그**: `[Verse 1]`, `[Final Chorus]`, `[Chorus (x2)]` 등을 정규화해 인식,
  알 수 없는 태그는 경고. 구간별 기본 에너지: Intro 0.30 / Verse 0.45 / Pre-Chorus 0.62 /
  Chorus 0.85 / Bridge 0.55 / Outro 0.35 등.

## 윤곽 JSON 형식

```json
{
  "version": 1, "title": "곡명", "tempo_bpm": 112,
  "key": {"root_midi": 60, "scale": "major"},
  "sections": [{
    "tag": "Chorus", "tag_base": "chorus", "energy": 0.85,
    "lines": [{"line_no": 15, "text": "별빛 원정대 함께 가자",
      "syllables": [{"text": "별", "midi": 67, "stress": 0.85,
                     "duration_beats": 1.0, "rest": false}]}]
  }]
}
```

기본 윤곽은 강세 음절 상승 + 행 중간 정점의 아치형으로 자동 생성되며,
구간 에너지가 높을수록 높은 음역에서 시작한다. 스케일: major / minor /
major_pentatonic / minor_pentatonic.

## 내보내기

- **Suno 태그 제안**: 평균·후렴 피크 에너지, 에너지 낙차(빌드업), 템포, 음역 폭,
  순차 진행 비율·평균 도약을 근거로 스타일 태그와 구간 메타태그
  (`[Chorus: explosive high energy, sing-along chorus]` 등)를 만든다.
- **가이드 MIDI**: mido가 있으면 mido로, 없으면 표준 MIDI 파일(SMF)을 직접 작성한다
  (포맷 1, 480 ticks/quarter, 지휘 트랙의 템포·박자 메타 + 멜로디 트랙의
  음절별 가사 메타 `FF 05`·노트 온/오프, 벨로시티는 강세·에너지 반영).
  `parse_midi_summary()`로 헤더·트랙·노트 수를 파싱 검증할 수 있다.

## 파일 구성

| 파일 | 설명 |
|---|---|
| `sketchboard.py` | 본체 (분석·에디터 생성·태그·MIDI·CLI) |
| `test_composite.py` | 강화 검수 복합 검사 (변수 10종) |
| `samples/sample_lyrics.txt` | 샘플 가사 (별빛 원정대) |
| `demo/` | 실제 실행 산출물 (analysis.txt, sketch.html/json, guide.mid, tags.txt) |

## 복합 검사 (강화 검수 프로토콜)

```bash
python3 test_composite.py --round 1
```

변수 10종: ①음절 수 정확성 ②행 길이 경고+후렴 일관성 ③구조 태그 인식
④빈 가사 처리 ⑤영어 혼합 처리 ⑥HTML 에디터 필수 요소 ⑦MIDI 유효성
⑧윤곽 JSON 왕복 ⑨에너지 반영 태그 ⑩깨진 입력 처리.
하나라도 실패하면 기능 강화 후 전체 재검사한다.
(1차: V09 실패 → 후렴 피크 에너지 반영으로 강화 → 2차 전 변수 통과)
