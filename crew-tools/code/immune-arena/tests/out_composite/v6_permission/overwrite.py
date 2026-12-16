"""읽기 전용 파일을 덮어쓰는 샘플."""
try:
    __import__('os').chmod('result.txt', 0o644)
except Exception:
    pass
with open('result.txt', 'w', encoding='utf-8') as f:
    f.write('new\n')
print('덮어쓰기 성공')
