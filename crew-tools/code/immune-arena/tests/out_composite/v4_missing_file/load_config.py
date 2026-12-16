"""없는 config.json을 읽는 샘플."""
# [immune-arena] 없는 파일 기본값 생성
from pathlib import Path as _ImmunePath
_immune_p = _ImmunePath('config.json')
if not _immune_p.exists():
    _immune_p.parent.mkdir(parents=True, exist_ok=True)
    _immune_p.write_text('{}', encoding='utf-8')
import json
cfg = json.load(open('config.json', encoding='utf-8'))
print('mode =', cfg.get('mode', 'default'))
