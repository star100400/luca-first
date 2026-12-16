"""정상 테스트 스크립트: webp/json/md 출력을 만든다."""
import argparse
import json
from pathlib import Path

from PIL import Image


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=".")
    a = ap.parse_args()
    d = Path(a.outdir)
    d.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 200), (30, 90, 160)).save(d / "ok_output.webp")
    (d / "ok_output.json").write_text(
        json.dumps({"status": "ok", "items": [1, 2, 3]}), encoding="utf-8")
    (d / "ok_output.md").write_text("# 테스트 출력\n\n정상 생성됨.\n", encoding="utf-8")
    print("ok_script: 출력 3종 생성 완료")


if __name__ == "__main__":
    main()
