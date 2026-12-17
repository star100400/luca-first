# Suno 곡 팩

## 확정 형식으로 출력하기

- 곡 팩은 Title, Style, Lyrics 세 블록만으로 출력한다. 각 블록은 복사하기 쉽게 코드 블록으로 감싼다. 뼈대는 **Title** 코드 블록, **Style** 코드 블록, **Lyrics** 코드 블록 순서다.

- Exclude Styles 블록은 만들지 않는다. 사용자가 이번 요청에서 명시적으로 다르게 정한 경우에만 그 지시를 따른다.

- 제외하고 싶은 요소는 Style 안에서 긍정 치환으로 녹인다. 예를 들어 원하지 않는 보컬 대신 원하는 보컬을, 거친 질감 대신 원하는 믹스 질감을 직접 적는다.

- Style은 언어 지정으로 시작하고 BPM으로 끝낸다. 치환 태그를 넣을 때 BPM이 밀려나지 않게 마지막에 다시 확인한다.

- Lyrics의 구조 태그에는 세로줄 뒤에 연출 메타태그를 붙인다. 예를 들어 `[Chorus | full voice, choir]`처럼 구간마다 부르는 방식과 편성을 적는다.

## 만들기 전에 정하기

- 기존 곡의 재제작이면 원본 가사와 사용자가 살리려는 부분을 먼저 확인한다. 새로 쓰는 가사와 원본 유지 구간을 섞지 않는다.

- 가사 언어, 보컬 구성, 장르, BPM 중 결과를 크게 바꾸는 항목이 비어 있으면 짧은 선택지로 묻는다. 나머지는 정해서 진행한다.

- 로컬 최적화 도구가 있으면 `~/workspace/crew-tools/music/suno-optimizer/`의 도구와 `OUTPUT_FORMAT.md`를 먼저 확인한다. 도구 출력도 위 세 블록 형식과 대조한 뒤 전달한다.

## 전달 전 검수하기

- 세 블록이 모두 있고 Exclude 블록이 없는지 센다.

- Style 첫머리의 언어 지정과 끝의 BPM이 살아 있는지 확인한다.

- 모든 구조 태그에 연출 메타태그가 붙었는지 확인한다.

- 번역이나 해설을 곁들일 때는 코드 블록 밖에 둔다. 붙여넣을 본문에 섞지 않는다.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- 같은 곡의 A안과 B안을 만들 때는 Style의 한 축만 바꿔 비교 가능하게 한다. 가사와 형식을 함께 바꾸면 무엇이 효과를 냈는지 알 수 없다.

- 생성 결과가 어긋나면 Exclude를 되살리지 말고 긍정 치환 문구를 더 구체적으로 바꾼다.
