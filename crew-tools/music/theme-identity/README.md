# 캐릭터 테마송 아이덴티티 매니저 (theme-identity)

캐릭터별 **사운드 바이블**을 등록하고, 생성된 곡(WAV)이 그 캐릭터의 사운드 아이덴티티와
얼마나 일치하는지 0~100점으로 대조해 이탈 지점과 Suno 수정 프롬프트를 보고하는 CLI.

## 구성

| 파일 | 설명 |
|---|---|
| `theme_identity.py` | 본체 CLI (바이블 관리·시드·오디오 분석·대조) |
| `test_composite.py` | 강화 검수 복합 테스트 (변수 10종 동시 검사) |
| `bibles.json` | 바이블 저장소 (seed 실행 시 생성, 캐릭터 65명) |
| `samples/lira_match.wav` | 시연용 일치 샘플 (리라 바이블 맞춤 합성곡, 83 BPM) |
| `samples/lira_mismatch.wav` | 시연용 불일치 샘플 (150 BPM 저음 합성곡) |

## 사용법

```bash
# 1) 캐릭터 시트에서 초기 바이블 자동 생성 (클래스·성격·부서 키워드 매핑)
python3 theme_identity.py seed

# 2) 바이블 등록/조회
python3 theme_identity.py bible add 리라 --genre "orchestral pop" --bpm-min 95 --bpm-max 120 \
    --timbre "bright,ethereal" --vocal-range soprano \
    --motif-instrument "starlight harp" --motif-phrase "rising star arpeggio" \
    --forbidden "rap,distortion"
python3 theme_identity.py bible show 리라
python3 theme_identity.py bible list

# 3) 기준곡 음색 등록 (선택 — MFCC 거리로 음색 대조 정밀화)
python3 theme_identity.py bible set-ref 리라 ref.wav

# 4) 곡 분석 / 바이블 대조
python3 theme_identity.py analyze song.wav
python3 theme_identity.py check 리라 song.wav --tags "starlight harp, orchestral pop"
python3 theme_identity.py check 리라 song.wav --prompt "bright soprano, harp motif" --json
```

- 저장소 위치: 기본 `bibles.json`(스크립트 옆). `--store <경로>` 또는 환경변수 `THEME_IDENTITY_STORE`로 변경.
- 음역 지정: `soprano/alto/tenor/baritone/bass` 또는 `C4-C6` 같은 음이름 범위.
- WAV만 분석 가능. MP3 등은 `ffmpeg -i song.mp3 song.wav` 변환 안내를 출력한다.

## 사운드 바이블 스키마

```json
{
  "character": "리라",
  "vocal": {"timbre_keywords": ["bright", "ethereal"], "range_name": "soprano", "range_hz": [261.63, 1046.5]},
  "motif": {"instrument": "starlight harp", "phrase": "rising star arpeggio"},
  "genre": "orchestral ballad",
  "bpm": {"min": 73, "max": 93},
  "forbidden": ["off-key vocals", "muddy mix"],
  "reference": null
}
```

`seed`는 캐릭터 시트(`~/workspace/party/characters/*.md`)의 부서·클래스·성격 키워드를
장르/모티프 악기/BPM/음색으로 매핑해 초기 바이블을 만든다. 생성 후 `bible add --overwrite`로 다듬으면 된다.

## 오디오 분석

librosa가 설치돼 있으면 librosa를, 없으면 numpy/scipy 간이 구현을 쓴다.

- **템포 추정**: 스펙트럼 플럭스 온셋 엔벨로프의 자기상관 + 고조파 합산
  (`ac[lag] + ac[2lag]/2 + ac[3lag]/3 + ac[4lag]/4`). 단순 최대값 방식의 옥타브 오류
  (120 BPM을 60으로 추정)를 고조파 합산으로 해결했다.
- **스펙트럼 중심**: STFT 크기 가중 평균 주파수 (440Hz 사인파 → 442Hz로 검증).
- **MFCC 유사 특징**: 멜 필터뱅크 26개 + 로그 + DCT-II, 13계수 프레임 평균.
- **피치**: 자기상관 기반 프레임 피치의 중앙값 (음역 대조용).

## 대조 점수 (100점)

| 항목 | 배점 | 기준 |
|---|---|---|
| BPM | 30 | 바이블 범위 안이면 만점, 벗어나면 거리 비례 감점 |
| 음색 | 25 | 스펙트럼 중심이 음색 키워드 기대 대역 안인지 (+기준곡 MFCC 거리) |
| 음역 | 15 | 피치 중앙값이 바이블 음역 안인지 |
| 모티프 | 15 | 메타데이터(--tags/--prompt/--meta)에 모티프 악기·프레이즈가 있는지 |
| 장르 | 15 | 메타데이터에 바이블 장르가 있는지 |
| 금지 요소 | -12/건 | 메타데이터에 금지 요소가 있으면 감점 |

판정: 75점 이상 "일치", 50~74 "부분 일치", 50 미만 "불일치".
이탈 지점마다 사유를 적고, Suno 스타일 태그 + 문장 형태의 수정 프롬프트를 함께 낸다.

## 검수 (강화 프로토콜)

```bash
python3 test_composite.py
```

변수 10종(등록·조회 왕복 / 시드 생성 / 템포 정확성 / 스펙트럼 중심 / BPM 이탈 /
금지 요소 / 일치 고득점 / 불일치 저득점 / 깨진 오디오 / 없는 캐릭터)을 하나의 복합
문제로 동시 검사한다. 1차 검사 8/10 → 템포 옥타브 오류를 고조파 합산으로 강화 →
2차 검사 10/10 통과.

## 시연 결과 (2026-12-16)

- `seed`: 캐릭터 시트 65명 파싱 → 바이블 65개 생성.
- 리라 일치 샘플: **100.0점** (템포 83.25 BPM, 중심 1338Hz, 피치 660Hz).
- 리라 불일치 샘플: **22.3점** (BPM·음색·음역·모티프·장르 5건 이탈 + 수정 프롬프트 생성).
