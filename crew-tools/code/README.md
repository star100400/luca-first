# 루루 크루 코드 작성부 도구 (crew-tools/code)

코드 작성부(부서장 단우) 제작팀이 만든 검수 게이트 CLI 도구 2종.
루카와 서브에이전트가 실제 업무에서 터미널로 직접 실행해 쓰는 도구다.

- 의존성: Python 3 표준 라이브러리 + Pillow, numpy (기존 설치본 사용, 신규 설치 없음)
- 공통 규칙: 검수 게이트는 통과/실패를 **종료 코드(0=통과, 1=실패)**와 **리포트 파일(Markdown + 같은 이름의 JSON)**로 알린다.

---

## 1. code_gate.py — 코드 품질 게이트

대상 Python 스크립트(들)의 문법 검사, 선택적 실행 테스트, 출력 파일 검증을 수행한다.

### 검사 항목

1. 스크립트 존재 여부 + 문법 검사 (`py_compile`)
2. `--run` 지정 시: 문법 검사를 통과한 스크립트를 서브프로세스로 실행해 종료 코드 확인 (stdout/stderr 끝부분을 리포트에 기록)
3. `--output` 지정 시: 출력 파일 존재, 비어 있지 않음(최소 크기), 형식 검증
   - 이미지(webp/png/jpg/gif/bmp): Pillow 전체 디코딩(`load()`까지 강제 — `verify()`를 통과하는 절단 JPEG 등도 검출) + 확장자와 실제 형식 일치, 해상도 기록
   - json: 파싱 가능 여부 + 최상위 구조 기록
   - md/txt/csv: UTF-8 디코딩 + 비어 있지 않음 + 줄 수 기록
   - 그 외 확장자: 존재·크기만 확인

### 사용법

```bash
# 문법 검사만
python3 code_gate.py my_script.py

# 실행 테스트 + 출력 파일 검증
python3 code_gate.py gen_image.py --run --output result.webp --output report.json

# 스크립트 인자 전달, 여러 스크립트 동시 검사
python3 code_gate.py a.py b.py --run --run-args "--outdir out" \
    --output out/a.webp --timeout 300 --report gate_report.md
```

### 주요 옵션

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--run` | 꺼짐 | 스크립트를 실제로 실행한다 |
| `--run-args "..."` | 없음 | 실행 시 스크립트에 넘길 인자 문자열 |
| `--timeout` | 120 | 실행 타임아웃(초) |
| `--expect-exit` | 0 | 실행 시 기대 종료 코드 |
| `--cwd` | 현재 디렉터리 | 실행 작업 디렉터리 |
| `--output FILE` | 없음 | 검증할 출력 파일 (반복 지정 가능) |
| `--min-size` | 1 | 출력 파일 최소 크기(바이트) |
| `--report` | `code_gate_report.md` | Markdown 리포트 경로 (같은 이름의 `.json`도 생성) |

### 입력/출력 형식

- 입력: 검사할 `.py` 스크립트 경로(들), 선택적으로 기대 출력 파일 경로
- 출력: 표준 출력 요약 1줄 + 실패 목록, 리포트 파일 2개(`.md` 사람이 읽는 판정표, `.json` 기계 판독용 전체 결과)

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 통과 — 모든 검사 정상 |
| 1 | 실패 — 문법 오류, 실행 실패, 출력 검증 실패 중 1건 이상 (리포트에 사유 기록) |
| 2 | 사용법 오류 (argparse) |

---

## 2. composite_qa.py — 합성 이미지 검수 게이트

합성 결과 이미지(단체샷 등)의 유효성·해상도·흰 배경 잔재를 검사하고, 기대 인원 수와 컷아웃 수를 대조하며, 컨택트 시트를 생성한다.

### 검사 항목

1. 파일 유효성: 존재, 크기 > 0, Pillow 전체 디코딩(`load()`까지 강제) + 확장자와 실제 형식 일치 검증 (PNG를 .webp로 위조한 파일도 검출)
2. 해상도: 최소 가로/세로 기준 (`--min-width`, `--min-height`)
3. 흰 배경 잔재: 이미지 가장자리 띠(짧은 변의 1%, 최소 4px)의 근백색(RGB 최소값 > 240) 픽셀 비율
   - 실패 기준 25% 초과 → FAIL (모델 시트 흰 배경이 합성본에 남은 경우 탐지)
   - 경고 기준 10% 초과 → 리포트에 ⚠️ 경고 (판정은 통과 유지)
   - 실측 기준값: 정상 단체샷 0~0.85%, 흰 배경 모델 시트 100%
4. 투명 알파 잔재: 알파 채널이 있는 이미지(RGBA/LA/투명 팔레트)는 가장자리 띠의 투명(알파 < 128) 픽셀 비율 검사
   - 실패 기준: 가장자리 투명 비율 25% 초과 또는 전체 투명 비율 50% 초과 → FAIL (배경 없이 컷아웃만 남은 합성본 탐지)
   - 경고 기준: 가장자리 투명 비율 10% 초과 → ⚠️ 경고 (판정은 통과 유지). 전부 불투명한 RGBA는 통과
5. 인원 수 대조: `--expected` 기대 인원과 `--cutouts-dir`에서 `--cutout-pattern`에 맞는 파일 수 대조
6. 컨택트 시트: 합성 결과(해상도·흰 픽셀 비율·판정 라벨)와 컷아웃/모델 시트 썸네일(이름 라벨)을 격자로 배치한 이미지 생성 — 눈검수용. 저장에 실패해도 크래시하지 않고 실패로 기록하며 리포트(.md/.json)를 남긴다

### 사용법

```bash
# 62명 단체샷 + 부서 단체샷 검수, 인원 대조, 컨택트 시트 생성
python3 composite_qa.py \
  ~/workspace/party/characters/images/lulu-crew-group-photo-62.webp \
  ~/workspace/party/characters/images/dept-code-group-photo.webp \
  --expected 62 \
  --cutouts-dir ~/workspace/party/characters/images \
  --cutout-pattern '*-model-sheet.webp' \
  --contact-sheet contact_sheet.webp \
  --report composite_qa_report.md

# 합성본만 빠르게 검사 (컨택트 시트 생략)
python3 composite_qa.py group.webp --contact-sheet none
```

### 주요 옵션

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--expected` | 없음 | 기대 인원 수 |
| `--cutouts-dir` | 없음 | 컷아웃/모델 시트 디렉터리 |
| `--cutout-pattern` | `*-model-sheet.webp` | 컷아웃 파일 패턴 (fnmatch) |
| `--min-width` / `--min-height` | 1024 / 512 | 최소 해상도 |
| `--edge-fail` / `--edge-warn` | 0.25 / 0.10 | 가장자리 흰 픽셀 비율 실패/경고 기준 |
| `--contact-sheet` | `contact_sheet.webp` | 컨택트 시트 경로 (`none`이면 생략) |
| `--sheet-cols` / `--thumb-width` | 6 / 260 | 컨택트 시트 열 수 / 썸네일 가로 px |
| `--no-cutouts-in-sheet` | 꺼짐 | 시트에 컷아웃 썸네일을 넣지 않는다 |
| `--report` | `composite_qa_report.md` | Markdown 리포트 경로 (`.json`도 생성) |

### 입력/출력 형식

- 입력: 합성 이미지 경로(들), 선택적으로 기대 인원과 컷아웃 디렉터리
- 출력: 표준 출력 판정 요약, 리포트 파일 2개(`.md` + `.json`), 컨택트 시트 이미지(webp/png 등 확장자대로 저장)

### 종료 코드

| 코드 | 의미 |
|---|---|
| 0 | 통과 — 모든 합성본 정상 + 인원 수 일치 |
| 1 | 실패 — 디코딩 실패, 해상도 미달, 흰 배경 잔재, 인원 수 불일치, 컨택트 시트 생성 실패 중 1건 이상 |
| 2 | 사용법 오류 (argparse) |

---

## 테스트 (tests/)

```bash
cd ~/workspace/crew-tools/code

# code_gate 통과 케이스 (정상 스크립트 실행 + 출력 3종 검증) → 종료 코드 0
python3 code_gate.py tests/ok_script.py --run --run-args "--outdir tests/out" \
  --output tests/out/ok_output.webp --output tests/out/ok_output.json \
  --output tests/out/ok_output.md --report tests/out/code_gate_pass_report.md

# code_gate 실패 케이스 (문법 오류) → 종료 코드 1
python3 code_gate.py tests/bad_syntax.py --report tests/out/code_gate_syntax_fail_report.md

# composite_qa 통과 케이스 (62명 단체샷 + 코드부 단체샷) → 종료 코드 0
python3 composite_qa.py ~/workspace/party/characters/images/lulu-crew-group-photo-62.webp \
  ~/workspace/party/characters/images/dept-code-group-photo.webp \
  --expected 62 --cutouts-dir ~/workspace/party/characters/images \
  --contact-sheet tests/out/contact_sheet.webp \
  --report tests/out/composite_qa_pass_report.md
```

- `tests/ok_script.py` — webp/json/md 출력을 만드는 정상 스크립트
- `tests/bad_syntax.py` — 의도적 문법 오류 스크립트
- `tests/runtime_fail.py` — 문법은 정상이나 실행 시 종료 코드 3으로 실패하는 스크립트
- `tests/out/` — 테스트 실행 산출물(리포트, 컨택트 시트, 샘플 출력)

### 강화 검수 프로토콜 (test_composite.py)

도구별로 테스트 변수 10가지(결함·케이스 유형)를 정하고, 결함과 정상 케이스를 섞은 복합 문제를 한 번의 실행으로 전부 걸러내는지 검사한다. 정상 전용 실행도 함께 돌려 오탐이 없는지 확인한다. 변수 20개를 전부 정확히 잡아내야 통과(종료 코드 0)이며, 하나라도 놓치거나 오탐하면 불가(종료 코드 1) — 도구를 강화한 뒤 복합 문제 전체를 다시 검사한다.

```bash
cd ~/workspace/crew-tools/code
python3 test_composite.py   # 통과 시 종료 코드 0, 불가 시 1
```

- 변수: code_gate G1 문법 오류 / G2 없는 스크립트 / G3 실행 실패 / G4 타임아웃 / G5 출력 없음 / G6 빈 출력 / G7 확장자 위조 / G8 깨진 JSON / G9 깨진 이미지(절단 JPEG·WEBP) / G10 정상 통과. composite_qa C1 흰 배경 잔재 / C2 투명 알파 잔재 / C3 경고 구간 / C4 깨진·위조 이미지 / C5 해상도 부족 / C6 없는 파일 / C7 0바이트 / C8 인원 수 불일치 / C9 컨택트 시트 저장 실패 처리 / C10 정상 통과(실자산 62명 단체샷·부서 단체샷·인원 일치·시트 생성)
- 픽스처는 실행 시 `tests/fixtures/` 아래에 결정적으로 생성되고, 리포트·컨택트 시트·요약(`summary.json`)은 `tests/out_composite/` 아래에 남는다. 재검사는 같은 명령을 다시 실행하면 된다.
- 검수 이력: 2026-12-16 1차 검사 불가(16/20 — G9 절단 JPEG, C2 투명 알파, C4 확장자 위조, C9 시트 저장 크래시를 놓침) → 두 도구 강화(이미지 전체 디코딩 강제, 확장자-형식 일치·투명 알파 검사 추가, 시트 저장 실패 시 리포트 유지) → 2차 검사 통과(20/20).
