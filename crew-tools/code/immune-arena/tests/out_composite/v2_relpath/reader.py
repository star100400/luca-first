"""상대 경로로 data.txt를 읽는 샘플."""
from pathlib import Path
text = open((str(Path(__file__).parent / 'data.txt')), encoding='utf-8').read().strip()
assert text == 'SECRET-42', f'내용 불일치: {text!r}'
print('읽기 성공:', text)
