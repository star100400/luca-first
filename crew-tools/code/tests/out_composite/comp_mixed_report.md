# composite_qa 리포트 — FAIL

- 검사 시각: 2026-12-16 07:58:11 UTC
- 최종 판정: **FAIL** (실패 10건)

## 합성 이미지 검사

- ❌ `fx_white.webp` — WEBP 1600x900 RGB, 3020B, 가장자리 흰 픽셀 1.0, 전체 흰 픽셀 0.8737
  - 오류: 가장자리 흰 픽셀 비율 100.0% > 실패 기준 25% (흰 배경 잔재 의심)
- ❌ `fx_white246.webp` — WEBP 1600x900 RGB, 3030B, 가장자리 흰 픽셀 1.0, 전체 흰 픽셀 0.8725
  - 오류: 가장자리 흰 픽셀 비율 100.0% > 실패 기준 25% (흰 배경 잔재 의심)
- ❌ `fx_transparent.webp` — WEBP 1600x900 RGBA, 3128B, 가장자리 흰 픽셀 0.0, 전체 흰 픽셀 0.0
  - 오류: 투명 알파 잔재: 가장자리 투명 비율 100.0%, 전체 투명 비율 74.9% (배경 없는 합성본 의심)
- ✅ `fx_warn.webp` — WEBP 1600x900 RGB, 2866B, 가장자리 흰 픽셀 0.1235, 전체 흰 픽셀 0.0038
  - ⚠️ 가장자리 흰 픽셀 비율 12.3% > 경고 기준 10%
- ❌ `fx_ctrunc.webp` — None NonexNone None, 576032B, 가장자리 흰 픽셀 None, 전체 흰 픽셀 None
  - 오류: 이미지 디코딩 실패: OSError: could not create decoder object
- ❌ `fx_text.webp` — None NonexNone None, 33B, 가장자리 흰 픽셀 None, 전체 흰 픽셀 None
  - 오류: 이미지 디코딩 실패: UnidentifiedImageError: cannot identify image file '/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_text.webp'
- ❌ `fx_cspoof.webp` — PNG 1600x900 RGB, 6389B, 가장자리 흰 픽셀 0.0, 전체 흰 픽셀 0.0
  - 오류: 확장자 .webp 기대 형식 WEBP, 실제 PNG
- ❌ `fx_small.webp` — WEBP 320x200 RGB, 200B, 가장자리 흰 픽셀 0.0, 전체 흰 픽셀 0.0
  - 오류: 해상도 320x200 < 최소 1024x512
- ❌ `fx_missing_comp.webp` — None NonexNone None, NoneB, 가장자리 흰 픽셀 None, 전체 흰 픽셀 None
  - 오류: 파일이 없음
- ❌ `fx_zero.webp` — None NonexNone None, 0B, 가장자리 흰 픽셀 None, 전체 흰 픽셀 None
  - 오류: 파일 크기가 0
- ✅ `lulu-crew-group-photo-62.webp` — WEBP 2288x1088 RGB, 1061864B, 가장자리 흰 픽셀 0.0085, 전체 흰 픽셀 0.0338
- ✅ `dept-code-group-photo.webp` — WEBP 2288x1088 RGB, 900914B, 가장자리 흰 픽셀 0.0, 전체 흰 픽셀 0.0112

## 인원 수 대조

- 컷아웃 패턴 `*-model-sheet.webp` in `/home/hatch/workspace/crew-tools/code/tests/fixtures/cutouts61`: **61장** / 기대 62명 → 불일치
- 오류: 컷아웃 61장 ≠ 기대 인원 62명

## 컨택트 시트

- `/home/hatch/workspace/crew-tools/code/tests/out_composite/comp_mixed_sheet.webp` (1616x3700, 71580B, 합성 8장 + 컷아웃 61장)

## 실패 목록

- fx_white.webp: 가장자리 흰 픽셀 비율 100.0% > 실패 기준 25% (흰 배경 잔재 의심)
- fx_white246.webp: 가장자리 흰 픽셀 비율 100.0% > 실패 기준 25% (흰 배경 잔재 의심)
- fx_transparent.webp: 투명 알파 잔재: 가장자리 투명 비율 100.0%, 전체 투명 비율 74.9% (배경 없는 합성본 의심)
- fx_ctrunc.webp: 이미지 디코딩 실패: OSError: could not create decoder object
- fx_text.webp: 이미지 디코딩 실패: UnidentifiedImageError: cannot identify image file '/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_text.webp'
- fx_cspoof.webp: 확장자 .webp 기대 형식 WEBP, 실제 PNG
- fx_small.webp: 해상도 320x200 < 최소 1024x512
- fx_missing_comp.webp: 파일이 없음
- fx_zero.webp: 파일 크기가 0
- 인원 대조 실패: 컷아웃 61장 ≠ 기대 인원 62명
