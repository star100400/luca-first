"""인코딩 지정 없이 파일을 읽는 샘플."""
text = open('msg.txt', encoding='cp949', errors='replace').read()
assert 'OK' in text, 'OK 마커 없음'
print('읽기 성공:', text.strip())
