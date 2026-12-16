import pathlib
src = pathlib.Path('copied.txt').read_text(encoding='utf-8')
pathlib.Path('result.txt').write_text(src.upper(), encoding='utf-8')
print('transform done')
