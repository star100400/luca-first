"""없는 out/ 디렉터리에 쓰는 샘플."""
from pathlib import Path
Path('out').mkdir(parents=True, exist_ok=True)
with open('out/result.txt', 'w', encoding='utf-8') as f:
    f.write('done\n')
print('쓰기 성공')
