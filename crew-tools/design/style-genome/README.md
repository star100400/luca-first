# 스타일 게놈 랩 (Style Genome Lab)

이미지 집합의 스타일을 수치화한 **스타일 게놈** JSON을 만들고, 새 자산의
스타일 드리프트를 측정하며, 색보정 LUT 이식으로 자산을 게놈 쪽으로 보정한다.
표정 12종 매트릭스의 빈칸과 생성 프롬프트 발급도 포함한다.
의존성은 PIL·numpy뿐이다.

## 사용법

```bash
# 1) 게놈 생성 (이미지 집합 → genome.json)
python3 style_genome.py build ~/workspace/party/characters/images/*-model-sheet.webp -o genome.json

# 2) 드리프트 측정 (점수·판정·이탈 항목·이식 제안)
python3 style_genome.py drift genome.json new_asset.webp
python3 style_genome.py drift genome.json new_asset.webp --json

# 3) 이식 (화이트밸런스 + 감마·채도 LUT 보정본 출력, 전후 점수 비교)
python3 style_genome.py transplant genome.json drifted.webp -o fixed.webp --json

# 4) 표정 12종 빈칸·프롬프트 발급
python3 style_genome.py expressions bibi --md -o bibi-expressions.md
python3 style_genome.py expressions --all -o expression-matrix.json
```

종료 코드: `0` 정상 / `2` 입력 오류(빈 입력·유효 파일 없음·게놈 오류·없는 stem) /
`3` 이미지 처리 오류(깨진 파일). 깨진 파일은 빌드 시 건너뛰고 `skipped_files`에 기록한다.

## 게놈에 담기는 수치

| 항목 | 내용 |
|---|---|
| 팔레트 | 전경 픽셀 k-means 클러스터(기본 8종, RGB·HEX·가중치). 흰 배경 제외 |
| 색온도 | 전경 따뜻함 `(R-B)/(R+B)` + 배경 지표 `warmth_bg`(상위 10% 밝기 픽셀 기준) |
| 명암 분포 | 밝기 평균·표준편차·p10/p50/p90, 8구간 히스토그램, 하이라이트 밝기(p95) |
| 채도 | 평균 채도 + 선명 채도(채도 0.25 초과 픽셀 평균) |
| 선 굵기 추정 | Sobel 에지 밀도·평균 그래디언트 기반 간이 추정 |
| 버전 관리 | `schema`, `genome_version`, `created_at`, `sample_count`, 원본 파일 목록, 이미지별 특징 |

## 드리프트 판정

점수 100점에서 항목별 감점을 뺀 값이다. 판정은 `PASS`(70+) / `WARN`(50+) / `DRIFT`(<50).

핵심 설계: 캐릭터마다 머리·의상 색이 달라 전경 평균값은 개체차가 크다.
그래서 감점은 **게놈 분산 대비 z점수**와 **최근접 표본 거리**로 계산하고,
전역 그레이딩 신호인 배경 색온도·하이라이트 밝기를 강하게 본다.
같은 스타일의 새 캐릭터는 통과하고, 색온도·명암이 틀어진 자산은 걸러진다.

항목: 팔레트(최근접 거리+색상분포), 색온도(배경), 밝기(하이라이트),
채도(선명 채도 z), 명암 히스토그램(최근접 거리), 에지 밀도, 선 굵기.
이탈 항목마다 이식 제안(색온도 LUT, 감마, 채도, 재생성 권장)이 붙는다.

## 이식 (transplant)

2패스 보정이다.

1. **화이트밸런스**: 밝은 픽셀 채널 평균을 게놈 하이라이트 수준으로 정규화한다.
   클리핑된 채널은 낮추지 않고 부족한 채널을 끌어올려 흰 배경을 복원한다.
2. **감마·채도 LUT**: 보정된 상태를 재측정해 중간톤 감마, 밝기 게인,
   선명 채도 비율을 맞춘다. 캐릭터 고유색 자체는 바꾸지 않는다.

출력 JSON에 적용 파라미터와 이식 전후 드리프트 점수가 함께 나온다.
팔레트 자체가 다른 자산(색상 회전 등)은 LUT로 다 못 고치므로 재생성을 권장한다.

## 표정 12종 매트릭스

기존 모델 시트 보유 4종: 결의·미소·놀람·진지함.
확장 8종: 기쁨·슬픔·분노·당황·졸림·자신감·부끄러움·집중.

`expressions <stem>`은 보유/빈칸 목록과 빈칸별 영어 생성 프롬프트를 발급한다.
프롬프트는 모델 시트를 참조해 동일 캐릭터를 유지하도록 설계됐다
(얼굴·머리·의상 고정, 표정만 교체, 게놈 스타일 일치 지시 포함).

## 파일

- `style_genome.py` — 본체 CLI (build / drift / transplant / expressions)
- `test_composite.py` — 강화 검수 프로토콜 복합 검사 (변수 10종)
- `genome.json` — 모델 시트 65장으로 만든 실제 게놈 v1.0
- `demo/` — 이식 시연 결과물, 표정 프롬프트 예시, 전 캐릭터 매트릭스
- `test_artifacts/` — 검사 변형 자산과 차수별 결과 JSON

## 검수

```bash
python3 test_composite.py --round N   # 변수 10종 전부 통과해야 종료 코드 0
```

변수: 게놈 생성 정상 / 동일 스타일 드리프트 낮음 / 색온도 변경 탐지 /
팔레트 이탈 탐지 / 명암 이탈 탐지 / 이식 후 드리프트 감소 /
표정 빈칸 정확성 / 깨진 파일 처리 / 빈 입력 처리 / 게놈 버전 필드 검증.
