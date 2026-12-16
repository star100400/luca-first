# 디자인·영상부 보조 도구

루루 크루 디자인·영상부(부서장 비비) 제작팀이 만든 CLI 도구 2종과 검수 테스트.
Python 3 표준 라이브러리 + Pillow, numpy, scipy만 사용한다(추가 설치 없음).
공통 의존성: `~/workspace/party/extract_lib.py`의 `extract_front(stem)`,
캐릭터 이미지 `~/workspace/party/characters/images/*-model-sheet.webp`,
캐릭터 시트 `~/workspace/party/characters/01~06-*.md`.

## 1. cutout_gate.py — 컷아웃 검수 게이트

모델 시트에서 정면 컷아웃을 추출해 합성 전 결함을 탐지한다.

탐지 항목: 몸통 잘림(가장자리 연속 접촉), 정면·측면 중복(머리 후보+몸통 컬럼+컬럼 사이 골),
비정상 종횡비, 흰 잔재(프린지 근백색·분리된 근백색 덩어리), 투명도 깨짐,
해상도 부족, 하단 그림자 의심 컴포넌트, 추출 실패(파일 누락·깨진 파일).
구버전(`-v1`) 파일이 있으면 검사에서 제외하고 경고로 알린다.

```bash
python3 cutout_gate.py                      # 62명 전원 검사
python3 cutout_gate.py --stems bibi,luca    # 특정 캐릭터만
python3 cutout_gate.py --save-cutouts ./cutouts   # 컷아웃 PNG도 저장
python3 cutout_gate.py --out-dir ./reports        # 리포트 위치 지정
```

- 입력: `--party-dir`(기본 `~/workspace/party`), `--images-dir`, `--stems`
- 출력: `reports/cutout-gate-report.html`(썸네일·판정 필터 포함),
  `reports/cutout-gate-report.json`(기계 판독용), 콘솔 요약
- 종료 코드: `0` FAIL 없음 / `1` FAIL 존재 / `2` 실행 오류
- 판정: FAIL(합성 불가) / WARN(육안 확인 권장) / PASS

## 2. asset_manifest.py — 에셋 명단 + 파생본 생성기

캐릭터 시트에서 이름·부서를 읽어 62명 명단 `manifest.json`을 만들고,
파생본(투명 컷아웃 PNG, 512×512 얼굴 크롭 PNG)을 `derivatives/`에 생성한다.

- 승인본은 `<stem>-model-sheet.webp`. `-v1` 파일이 함께 있으면 승인 버전을
  `v2`로 기록하고 구버전 혼입 경고를 출력한다.
- 명단 항목: stem, 이름, 부서, 소속 원문, 시트 파일, 이미지 파일·크기,
  승인 버전, 대체된 구버전 목록, sha256, 파생본 경로·얼굴 크롭 박스.
- 승인본 누락·이름 매핑 없음·이미지 손상은 오류로 기록한다(명단은 계속 생성).

```bash
python3 asset_manifest.py                   # 명단 + 파생본 전원 생성
python3 asset_manifest.py --skip-derivatives      # 명단만
python3 asset_manifest.py --stems bibi,luca       # 특정 캐릭터만
python3 asset_manifest.py --out ./manifest.json --derivatives-dir ./derivatives
```

- 입력: `--party-dir`(기본 `~/workspace/party`), `--stems`
- 출력: `manifest.json`, `derivatives/<stem>-cutout.png`, `derivatives/<stem>-face.png`
- 종료 코드: `0` 정상(경고 있어도 0) / `1` 오류 존재 / `2` 실행 오류

## 3. test_composite.py — 강화 검수 복합 테스트

두 도구 각각 10가지 결함 변수 + 정상 케이스를 한 번에 검사한다.
전부 통과해야 종료 코드 0. 도구 수정 후에는 반드시 다시 실행한다.

```bash
python3 test_composite.py
```

- cutout_gate 변수: 몸통 잘림, 측면 중복, 흰 잔재, 비정상 종횡비, 파일 누락,
  깨진 파일, 구버전 혼입, 투명도 깨짐, 해상도 부족, 소품 머리 오탐 방지
  (+ 정상 케이스 3종: 합성 정상 몸통, 정상 파일, 실제 62명 FAIL 0)
- asset_manifest 변수: 정상 명단·부서 분포, 구버전 혼입 경고, 승인본 누락,
  이름 매핑 없음, 시트에 없는 이미지, 승인본 없는 구버전, 파생본 생성,
  얼굴 크롭 정확성, sha256·크기 메타, 깨진 승인본
