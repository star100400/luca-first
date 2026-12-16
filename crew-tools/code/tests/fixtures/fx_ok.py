"""정상 픽스처: webp/json/md 출력을 만든다."""
import argparse, json
from pathlib import Path
from PIL import Image

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--outdir', default='.')
    a = ap.parse_args(); d = Path(a.outdir); d.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (640, 400), (30, 90, 160)).save(d / 'ok_output.webp')
    (d / 'ok_output.json').write_text(json.dumps({'status': 'ok'}), encoding='utf-8')
    (d / 'ok_output.md').write_text('# 정상 출력\n', encoding='utf-8')
    print('fx_ok 완료')

if __name__ == '__main__':
    main()
