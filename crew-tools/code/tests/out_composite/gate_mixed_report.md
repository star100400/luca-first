# code_gate 리포트 — FAIL

- 검사 시각: 2026-12-16 07:58:08 UTC
- 최종 판정: **FAIL** (실패 11건)

## 스크립트 검사

- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_bad_syntax.py` — 문법 오류
  - 오류: File "/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_bad_syntax.py", line 4
    def broken(:
               ^
SyntaxError: invalid syntax
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_missing_script.py` — 문법 오류
  - 오류: 파일이 없음
- ✅ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_runtime_fail.py` — 문법 정상
  - 실행: `/usr/bin/python3 /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_runtime_fail.py --outdir /home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out` → 종료 코드 3 (0.027s) 실패
  - 실행 오류: 종료 코드 3 (기대 0)
  - stderr 끝부분: `실패`
- ✅ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_timeout.py` — 문법 정상
  - 실행: `/usr/bin/python3 /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_timeout.py --outdir /home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out` → 종료 코드 None (2.004s) 실패
  - 실행 오류: 타임아웃 2.0s 초과
- ✅ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_ok.py` — 문법 정상
  - 실행: `/usr/bin/python3 /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_ok.py --outdir /home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out` → 종료 코드 0 (0.189s) 정상

## 출력 파일 검사

- ❌ `/home/hatch/workspace/crew-tools/code/tests/out_composite/fx_missing_output.webp` — NoneB, 형식 None, 
  - 오류: 출력 파일이 없음
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_empty.json` — 0B, 형식 None, 
  - 오류: 파일 크기 0B < 최소 1B (비어 있음/너무 작음)
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_whitespace.md` — 9B, 형식 MD, 3줄, 9자
  - 오류: 텍스트 내용이 비어 있음
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_spoofed.webp` — 6389B, 형식 PNG, 1600x900 RGB
  - 오류: 확장자 .webp 기대 형식 WEBP, 실제 PNG
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_broken.json` — 14B, 형식 None, 
  - 오류: 형식 검증 실패: JSONDecodeError: Expecting value: line 1 column 15 (char 14)
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_truncated.jpg` — 85000B, 형식 None, 
  - 오류: 형식 검증 실패: OSError: image file is truncated (100 bytes not processed)
- ❌ `/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_truncated.webp` — 576032B, 형식 None, 
  - 오류: 형식 검증 실패: OSError: could not create decoder object
- ✅ `/home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out/ok_output.webp` — 536B, 형식 WEBP, 640x400 RGB
- ✅ `/home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out/ok_output.json` — 16B, 형식 JSON, 최상위 타입 dict, 키 1개
- ✅ `/home/hatch/workspace/crew-tools/code/tests/out_composite/gate_mixed_out/ok_output.md` — 16B, 형식 MD, 1줄, 8자

## 실패 목록

- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_bad_syntax.py: 문법 검사 실패 — File "/home/hatch/workspace/crew-tools/code/tests/fixtures/fx_bad_syntax.py", line 4
    def broken(:
               ^
SyntaxError: invalid syntax
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_missing_script.py: 문법 검사 실패 — 파일이 없음
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_runtime_fail.py: 실행 실패 — 종료 코드 3 (기대 0)
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_timeout.py: 실행 실패 — 타임아웃 2.0s 초과
- /home/hatch/workspace/crew-tools/code/tests/out_composite/fx_missing_output.webp: 출력 검증 실패 — 출력 파일이 없음
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_empty.json: 출력 검증 실패 — 파일 크기 0B < 최소 1B (비어 있음/너무 작음)
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_whitespace.md: 출력 검증 실패 — 텍스트 내용이 비어 있음
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_spoofed.webp: 출력 검증 실패 — 확장자 .webp 기대 형식 WEBP, 실제 PNG
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_broken.json: 출력 검증 실패 — 형식 검증 실패: JSONDecodeError: Expecting value: line 1 column 15 (char 14)
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_truncated.jpg: 출력 검증 실패 — 형식 검증 실패: OSError: image file is truncated (100 bytes not processed)
- /home/hatch/workspace/crew-tools/code/tests/fixtures/fx_truncated.webp: 출력 검증 실패 — 형식 검증 실패: OSError: could not create decoder object
