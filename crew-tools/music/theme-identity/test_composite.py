#!/usr/bin/env python3
"""test_composite.py — 테마송 아이덴티티 매니저 강화 검수 복합 테스트.

변수 10종을 하나의 복합 문제로 만들어 한 번에 전부 검사한다.
하나라도 실패하면 전체 실패로 보고하며, 기능 강화 후 전체 재검사해야 한다.

변수 목록:
  V1  바이블 등록·조회 왕복     — add 후 show --json이 등록값과 정확히 일치
  V2  시트 기반 시드 생성        — 캐릭터 시트 60명 이상 파싱, 리라 바이블 생성
  V3  템포 추정 정확성           — 합성 클릭 트랙 120/90 BPM을 ±3 BPM 이내 추정
  V4  스펙트럼 중심 계산 검증    — 440Hz 사인파 중심 ±50Hz, 2000Hz가 더 높음
  V5  BPM 이탈 탐지              — 바이블 90~110에 160 BPM 곡 -> 이탈 보고+저점
  V6  금지 요소 탐지             — 메타데이터의 금지어(rap) 탐지+감점
  V7  일치 곡 고득점             — 바이블에 맞는 합성곡 75점 이상 (+기준곡 MFCC 경로)
  V8  불일치 곡 저득점           — 어긋난 합성곡 45점 이하, 일치 곡보다 낮음
  V9  깨진 오디오 처리           — 손상 WAV/비WAV를 트레이스백 없이 안내 처리
  V10 없는 캐릭터 처리           — 미등록 캐릭터 show/check를 안내 처리

실행: python3 test_composite.py   (종료 코드 0=전부 통과, 1=실패)
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from scipy.io import wavfile

HERE = Path(__file__).resolve().parent
CLI = HERE / "theme_identity.py"
sys.path.insert(0, str(HERE))
import theme_identity as ti  # noqa: E402

SR = 22050


def synth_click_melody(path, bpm, notes, dur=8.0, harmonics=(1.0, 0.5, 0.25), click_hz=2000):
    """클릭(비트) + 사인파 멜로디 합성 WAV를 만든다. 음표는 비트마다 바뀐다."""
    t = np.arange(int(SR * dur)) / SR
    y = np.zeros_like(t)
    beat = 60.0 / bpm
    n_beats = int(dur / beat)
    for i in range(n_beats):
        start = int(i * beat * SR)
        # 클릭: 30ms 감쇠 사인 버스트
        clen = int(0.03 * SR)
        ct = np.arange(clen) / SR
        click = 0.6 * np.sin(2 * np.pi * click_hz * ct) * np.exp(-ct * 120)
        y[start:start + clen] += click[:max(0, len(y) - start)]
        # 멜로디: 비트 구간 동안 지속 (짧은 페이드로 온셋 형성)
        f0 = notes[i % len(notes)]
        seg_len = int(beat * SR)
        st = np.arange(seg_len) / SR
        tone = sum(a * np.sin(2 * np.pi * f0 * (k + 1) * st) for k, a in enumerate(harmonics))
        env = np.minimum(1.0, st / 0.01) * np.minimum(1.0, (beat - st) / 0.02 + 0.2)
        y[start:start + seg_len] += 0.35 * tone * env[:max(0, len(y) - start)]
    y = np.clip(y / max(1e-9, np.abs(y).max()) * 0.9, -1, 1)
    wavfile.write(str(path), SR, (y * 32767).astype(np.int16))
    return path


def synth_sine(path, freq, dur=3.0):
    t = np.arange(int(SR * dur)) / SR
    y = 0.7 * np.sin(2 * np.pi * freq * t)
    wavfile.write(str(path), SR, (y * 32767).astype(np.int16))
    return path


def run_cli(store, *argv):
    env = {**os.environ, "THEME_IDENTITY_STORE": str(store)}
    r = subprocess.run([sys.executable, str(CLI), *argv],
                       capture_output=True, text=True, env=env, timeout=120)
    return r


def main():
    results = []

    def record(vid, name, ok, detail):
        results.append((vid, name, bool(ok), detail))
        print(f"  [{'PASS' if ok else 'FAIL'}] {vid} {name} — {detail}")

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        store = td / "bibles.json"

        # 합성 오디오 준비
        match_wav = synth_click_melody(td / "match.wav", 120, [659.25, 783.99, 880.0, 987.77])
        click90_wav = synth_click_melody(td / "click90.wav", 90, [523.25, 659.25, 783.99, 659.25])
        fast_wav = synth_click_melody(td / "fast.wav", 160, [659.25, 783.99, 880.0, 987.77])
        mismatch_wav = synth_click_melody(td / "mismatch.wav", 60, [110.0], harmonics=(1.0,), click_hz=300)
        sine440 = synth_sine(td / "sine440.wav", 440)
        sine2000 = synth_sine(td / "sine2000.wav", 2000)

        # V1 바이블 등록·조회 왕복
        r = run_cli(store, "bible", "add", "테스트리라", "--genre", "orchestral pop",
                    "--bpm-min", "110", "--bpm-max", "130", "--timbre", "bright,ethereal",
                    "--vocal-range", "soprano", "--motif-instrument", "starlight harp",
                    "--motif-phrase", "rising star arpeggio", "--forbidden", "rap,distortion")
        r2 = run_cli(store, "bible", "show", "테스트리라", "--json")
        try:
            b = json.loads(r2.stdout)
            ok = (r.returncode == 0 and b["genre"] == "orchestral pop"
                  and b["bpm"] == {"min": 110, "max": 130}
                  and b["vocal"]["timbre_keywords"] == ["bright", "ethereal"]
                  and b["vocal"]["range_name"] == "soprano"
                  and b["motif"]["instrument"] == "starlight harp"
                  and b["forbidden"] == ["rap", "distortion"])
            detail = f"add rc={r.returncode}, 조회 장르={b.get('genre')}, BPM={b.get('bpm')}"
        except Exception as e:
            ok, detail = False, f"조회 파싱 실패: {e} / stdout={r2.stdout[:200]}"
        record("V1", "바이블 등록·조회 왕복", ok, detail)

        # V2 시트 기반 시드 생성
        seed_store = td / "seed_bibles.json"
        r = run_cli(seed_store, "seed", "--json")
        try:
            s = json.loads(r.stdout)
            store_data = json.loads(seed_store.read_text(encoding="utf-8"))
            lira = store_data["bibles"].get("리라", {})
            ok = (r.returncode == 0 and s["total_characters"] >= 60
                  and len(s["created"]) >= 60 and lira.get("genre")
                  and lira["bpm"]["min"] < lira["bpm"]["max"]
                  and lira["motif"]["instrument"])
            detail = (f"파싱 {s.get('total_characters')}명, 생성 {len(s.get('created', []))}개, "
                      f"리라={lira.get('genre')}/{lira.get('bpm')}/{lira.get('motif', {}).get('instrument')}")
        except Exception as e:
            ok, detail = False, f"시드 실패: {e} / stderr={r.stderr[:200]}"
        record("V2", "시트 기반 시드 생성", ok, detail)

        # V3 템포 추정 정확성
        f120 = ti.analyze_audio(str(match_wav))
        f90 = ti.analyze_audio(str(click90_wav))
        ok = (f120["tempo_bpm"] is not None and abs(f120["tempo_bpm"] - 120) <= 3
              and f90["tempo_bpm"] is not None and abs(f90["tempo_bpm"] - 90) <= 3)
        record("V3", "템포 추정 정확성", ok,
               f"120 BPM 곡->{f120['tempo_bpm']} BPM, 90 BPM 곡->{f90['tempo_bpm']} BPM (허용 ±3)")

        # V4 스펙트럼 중심 계산 검증
        c440 = ti.analyze_audio(str(sine440))["spectral_centroid_hz"]
        c2000 = ti.analyze_audio(str(sine2000))["spectral_centroid_hz"]
        ok = abs(c440 - 440) <= 50 and c2000 > c440 + 1000 and abs(c2000 - 2000) <= 150
        record("V4", "스펙트럼 중심 계산 검증", ok,
               f"440Hz 사인->{c440:.0f}Hz, 2000Hz 사인->{c2000:.0f}Hz")

        # V5 BPM 이탈 탐지 (바이블 110~130에 160 BPM 곡)
        r = run_cli(store, "check", "테스트리라", str(fast_wav),
                    "--tags", "starlight harp orchestral pop", "--json")
        try:
            res = json.loads(r.stdout)
            bpm_dev = [d for d in res["deviations"] if "BPM 이탈" in d]
            ok = bool(bpm_dev) and res["subscores"]["bpm"] < 15
            detail = f"템포={res['features']['tempo_bpm']}, BPM점수={res['subscores']['bpm']}/30, 이탈={bpm_dev[:1]}"
        except Exception as e:
            ok, detail = False, f"check 실패: {e} / {r.stderr[:200]}"
        record("V5", "BPM 이탈 탐지", ok, detail)

        # V6 금지 요소 탐지 (메타데이터 기반)
        r = run_cli(store, "check", "테스트리라", str(match_wav),
                    "--tags", "starlight harp orchestral pop rap", "--json")
        try:
            res = json.loads(r.stdout)
            ok = ("rap" in res["forbidden_hits"] and res["subscores"]["forbidden_penalty"] == -12.0
                  and any("금지 요소" in d for d in res["deviations"]))
            detail = f"탐지={res['forbidden_hits']}, 감점={res['subscores']['forbidden_penalty']}, 총점={res['score']}"
        except Exception as e:
            ok, detail = False, f"check 실패: {e} / {r.stderr[:200]}"
        record("V6", "금지 요소 탐지", ok, detail)

        # V7 일치 곡 고득점 (+기준곡 MFCC 경로 확인)
        r = run_cli(store, "check", "테스트리라", str(match_wav),
                    "--tags", "starlight harp orchestral pop bright soprano rising star arpeggio",
                    "--json")
        try:
            res = json.loads(r.stdout)
            score_plain = res["score"]
            r_ref = run_cli(store, "bible", "set-ref", "테스트리라", str(match_wav))
            r2 = run_cli(store, "check", "테스트리라", str(match_wav),
                         "--tags", "starlight harp orchestral pop", "--json")
            res2 = json.loads(r2.stdout)
            ok = (score_plain >= 75 and r_ref.returncode == 0
                  and res2["mfcc_distance"] is not None and res2["mfcc_distance"] < 1.0
                  and res2["score"] >= 75
                  and "starlight harp" in res["fix_prompt"]["suno_style_tags"])
            detail = (f"일치곡 점수={score_plain} (세부 {res['subscores']}), "
                      f"기준곡 등록 후 MFCC 거리={res2['mfcc_distance']}, 점수={res2['score']}")
        except Exception as e:
            ok, detail = False, f"check 실패: {e} / {r.stderr[:200]}"
            score_plain = -1
        record("V7", "일치 곡 고득점", ok, detail)

        # V8 불일치 곡 저득점
        r = run_cli(store, "check", "테스트리라", str(mismatch_wav),
                    "--tags", "dark metal rap", "--json")
        try:
            res = json.loads(r.stdout)
            ok = res["score"] <= 45 and res["score"] < score_plain and len(res["deviations"]) >= 3
            detail = f"불일치곡 점수={res['score']} (일치곡 {score_plain}), 이탈 {len(res['deviations'])}건"
        except Exception as e:
            ok, detail = False, f"check 실패: {e} / {r.stderr[:200]}"
        record("V8", "불일치 곡 저득점", ok, detail)

        # V9 깨진 오디오 처리 (손상 WAV + 비WAV 포맷)
        broken = td / "broken.wav"
        broken.write_bytes(b"NOT-A-WAV-FILE" * 64)
        r1 = run_cli(store, "check", "테스트리라", str(broken))
        mp3 = td / "song.mp3"
        mp3.write_bytes(b"ID3 fake mp3 bytes")
        r2 = run_cli(store, "analyze", str(mp3))
        ok = (r1.returncode != 0 and "Traceback" not in r1.stderr and "오류" in r1.stderr
              and r2.returncode != 0 and "Traceback" not in r2.stderr and "WAV" in r2.stderr)
        record("V9", "깨진 오디오 처리", ok,
               f"손상WAV rc={r1.returncode} msg={r1.stderr.strip()[:60]!r} / mp3 rc={r2.returncode} msg={r2.stderr.strip()[:60]!r}")

        # V10 없는 캐릭터 처리
        r1 = run_cli(store, "bible", "show", "존재하지않는캐릭터")
        r2 = run_cli(store, "check", "존재하지않는캐릭터", str(match_wav))
        ok = (r1.returncode != 0 and "Traceback" not in r1.stderr and "바이블이 없습니다" in r1.stderr
              and r2.returncode != 0 and "Traceback" not in r2.stderr and "바이블이 없습니다" in r2.stderr)
        record("V10", "없는 캐릭터 처리", ok,
               f"show rc={r1.returncode}, check rc={r2.returncode}, 안내={r1.stderr.strip()[:60]!r}")

    passed = sum(1 for _, _, ok, _ in results if ok)
    print(f"\n복합 검사 결과: {passed}/10 통과")
    if passed == 10:
        print("전 변수 통과 — 강화 검수 프로토콜 충족")
        return 0
    failed = [vid for vid, _, ok, _ in results if not ok]
    print(f"실패 변수: {', '.join(failed)} — 기능 강화 후 전체 재검사 필요")
    return 1


if __name__ == "__main__":
    sys.exit(main())
