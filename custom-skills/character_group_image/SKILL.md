# 캐릭터 단체샷 제작과 검수

## 인원을 확정하기

- 만들기 전에 명단과 목표 인원을 숫자로 확정한다. 보고 문장의 인원은 이 숫자와 실제 배치 수가 일치할 때만 쓴다.

- 정확한 인원이 필요한 단체샷은 한 번의 이미지 생성으로 만들지 않는다. 생성 모델은 인원수를 지키지 못하므로 배경만 생성하고 캐릭터는 개별로 합성한다.

## 캐릭터를 합성하기

- 각 캐릭터의 모델 시트나 원본 이미지에서 정면 모습 하나만 오려낸다. 측면이나 뒷모습이 붙은 시트는 컴포넌트 단위로 분리해 중복 인물이 생기지 않게 한다.

- 로컬 추출 도구가 있으면 먼저 확인한다. 이 작업 공간에서는 `~/workspace/party/extract_lib.py`의 컴포넌트 기반 추출이 그 역할을 한다.

- 합성 전에 컷아웃 전원을 컨택트 시트 한 장으로 모아 확인한다. 몸통이 반쪽으로 잘린 컷, 다른 각도가 붙은 컷, 잔상이 남은 컷은 합성 전에 다시 오려낸다.

- 배경은 인물 없이 만들고 하단이나 배치 구역이 비어 있는지 확인한 뒤 캐릭터를 배치한다.

## 보고 전에 전장 검수하기

- 완성본 전장을 `muse.read`로 직접 열어 본다. 일부만 보거나 작업자의 완료 보고만 믿고 완료라고 말하지 않는다.

- 배치된 인원을 직접 세어 명단 수와 대조한다. 모자라거나 남으면 보고하지 말고 배치를 고친다.

- 반쪽으로 잘린 몸, 한 몸에 붙은 중복 각도, 흰 띠 같은 잔상, 배경에 남은 유령 인물을 찾는다.

- 단체샷이 여러 장이면 한 장씩 전부 열어 같은 기준으로 검수한다. 한 장이 통과했다고 나머지도 통과한 것으로 치지 않는다.

- 검수에서 찾은 결함과 고친 방법을 보고에 짧게 밝힌다. 확인하지 않은 항목은 확인한 것처럼 말하지 않는다.

## Available connectors

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.

## Alternatives for better results

- 인원이 많아 한 장에서 얼굴이 뭉개지면 그룹을 나눈 단체샷을 함께 만든다. 전원 샷의 인원 검수는 그대로 유지한다.

- 캐릭터 동일성이 흔들리면 새 생성보다 기존 모델 시트 컷아웃 합성을 우선한다.
