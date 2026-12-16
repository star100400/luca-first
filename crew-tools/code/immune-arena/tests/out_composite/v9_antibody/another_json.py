"""다른 파일이지만 같은 NameError:json 패턴."""
import json
payload = json.loads('{"a": 1}')
print('파싱 성공:', payload['a'])
