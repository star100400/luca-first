#!/usr/bin/env python3
"""Create the Notion page for the 18 special-feature development plans."""
import json, subprocess

CONTENT = r"""Muse에 현재 없는 특화 기능 18종을 6개 부서가 웹 조사(타 AI·현존 프로그램 사례) 근거로 제출한 개발 계획서다. 제출일 2026-12-16.

# 1. 정보탐색부 (가온) — 구조 / 공격 / 시간

## 1-1. ClaimGraph: 주장 단위 인용 그래프 + 논증 구조 감사
- **무엇을 하는가:** 보고서를 원자 주장 단위로 분해하고 주장마다 근거 스팬을 연결해 지지/부분지지/반박/언급/문맥이탈로 분류한다. Toulmin 구조 그래프로 단일출처 의존, 순환 인용, 출처 간 모순 쌍을 자동 표시하고 건강도 표를 자동 삽입한다.
- **왜 Muse에 없는가:** 현재 출처 검증기는 "인용이 존재하는가"까지만 본다. Scite는 인용 태도를 분류하고, Elicit는 문장 단위 인용을 차별점으로 삼는다.
  - [Scite 논문](https://direct.mit.edu/qss/article/2/3/882/102990/scite-A-smart-citation-index-that-displays-the)
  - [Elicit systematic review](https://elicit.com/solutions/systematic-review)
  - [Consensus](https://consensus.app/llms-full.txt)
- **힌트:** Scite Smart Citations, Elicit, Consensus Meter, Connected Papers
- **개발 계획:** Python 파이프라인(주장 분해→근거 연결→태도 분류→NetworkX 탐지) + Space 그래프 뷰. 난이도 중상, 검수 통과판 6~8일.
- **효과:** 검수가 "출처가 있나"에서 "주장이 버티나"로 격상.
- **리스크:** 태도 분류 오분류 → 근거 문장과 확신도 병행 표시.

## 1-2. Falsification Hunter: 적대적 반증 탐색 자동화
- **무엇을 하는가:** 핵심 주장마다 반증 조건을 사전 등록하고, 원 결론을 보지 못한 블라인드 적대 에이전트가 반증만 탐색한다. 철회 여부 조회와 "생존 보고서"(탐색 로그 포함)를 산출한다.
- **왜 Muse에 없는가:** 협력형 에이전트는 확증 편향이 구조적으로 발생한다.
  - [Devil's Advocate 사례](https://www.theagentictrader.com/setups/thesis-check-devils-advocate)
  - [LastSearch](https://glama.ai/mcp/servers/LastSearch-HQ/lastsearch)
  - [철회·정정 가이드](https://citeonce.com/guides/retractions-and-corrections)
- **힌트:** 반증주의, 레드팀, Retraction Watch
- **개발 계획:** 쿼리 템플릿 5종 → 블라인드 분리 → 철회 조회 → 생존 보고서. 난이도 중, 5~6일.
- **효과:** "자신 있게 말했는데 틀렸다" 사고 감소.
- **리스크:** 반증 없음은 참을 뜻하지 않음 → 탐색 범위 명시.

## 1-3. Claim Watchtower: 주장 유효기간 감시 + 재현성 캡슐
- **무엇을 하는가:** 주장에 유효기간을 부여해 cron 재검증(해시 diff, 철회, 링크 사망)하고 영향받는 보고서에 경고한다. 조사 과정을 봉인한 재현성 캡슐과 PRISMA 흐름도를 자동 생성한다.
- **왜 Muse에 없는가:** 메모리에 주장별 만료·재검증·근거 변경 감지가 없다.
  - [지식 노화 연구](https://wiki.wyrdwerk.com/failures/knowledge-base-decay)
  - [Elicit PRISMA](https://elicit.com/solutions/systematic-review)
- **힌트:** Crossref 철회 데이터, Dependabot식 감시
- **개발 계획:** SQLite 레지스트리 → 스냅샷·diff → cron 재검증 → 캡슐+대시보드. 난이도 중상, 8~10일.
- **효과:** "이 결론 아직 유효해?"에 감시탑이 먼저 답한다.
- **리스크:** 변경이 곧 무효는 아님 → 변동성 등급별 주기 차등.

**부서 우선순위:** 반증 헌터 → ClaimGraph → Watchtower

# 2. 코드 작성부 (단우) — 과거 / 미래 / 현재

## 2-1. 크로노포크: 서브에이전트 시간여행 디버거
- **무엇을 하는가:** 실행을 단계별 스팬으로 기록하고 과거 지점에서 분기해 이후만 격리 재실행한다. Space 타임라인에서 시점별 파일 상태와 산출물 비교를 보여준다.
- **왜 Muse에 없는가:** 서브에이전트는 최종 보고만 돌아오고 체크포인트·분기·부분 재실행이 없다.
  - [LangGraph time-travel](https://supraj.dev/books/langgraph/11-time-travel/)
  - [agentstep](https://pypi.org/project/agentstep/0.1.1/)
  - [Devin vs Claude Code](https://www.morphllm.com/comparisons/devin-vs-claude-code)
- **힌트:** LangGraph, Cursor Checkpoints, Devin Session Replay
- **개발 계획:** 스팬 기록 → git worktree 포크 → Space 타임라인. 난이도 중상, 약 6일.
- **효과:** "어느 단계에서 틀렸는지"를 단계 단위로 되돌림.
- **리스크:** 외부 부작용은 재생 불가 → 읽기 전용 스팬만 포크.

## 2-2. 블래스트 레이더: 변경 전 영향 시뮬레이션 & 비주얼 Diff
- **무엇을 하는가:** 변경 전에 의존성 그래프로 영향 범위와 위험 점수를 계산하고, 샌드박스 적용 후 테스트와 의미 단위 비주얼 Diff를 보여준다. 승인 후에만 실제 적용한다.
- **왜 Muse에 없는가:** 기존 품질 게이트는 변경 후 검사다.
  - [Windsurf Codemaps](https://computertech.co/windsurf-review/)
  - [Blast Radius 사례](https://dev.to/tamizuddin/how-i-added-a-blast-radius-map-to-my-ai-agent-it-caught-a-bug-before-ci-did-50k1)
- **힌트:** Windsurf Codemaps, Percy Visual AI
- **개발 계획:** 그래프 스캐너 → 영향 엔진 → 그림자 실행+Diff. 난이도 중, 약 6일.
- **효과:** 연쇄 파손 사전 차단.
- **리스크:** 동적 참조 누락, Diff 오탐 → 임계값 튜닝.

## 2-3. 면역 아레나: 자가치유 스크립트 진화 시스템
- **무엇을 하는가:** 스크립트 실패 시 에이전트 3개가 패치를 경쟁시키고 강화 프로토콜로 채점해 우승 패치만 승격한다. 실패 패턴→패치를 항체 DB에 저장해 재발 시 즉시 복구한다.
- **왜 Muse에 없는가:** 스크립트는 실패하면 보고하고 멈춘다.
  - [HEALER 논문](https://arxiv.org/pdf/2408.01055)
  - [paithon-jig](https://pypi.org/project/paithon-jig/0.1.0/)
- **힌트:** HEALER, Arena COMPETE, Devin Self-Healing
- **개발 계획:** 런타임 봉투 → 치료 루프 → 아레나 경쟁 → 항체 DB. 난이도 상, 약 8일.
- **효과:** 밤사이 cron 실패가 스스로 낫는다.
- **리스크:** 잘못된 패치의 오염 → 승격 전 강화 프로토콜+백업 필수.

**부서 우선순위:** 블래스트 레이더 → 크로노포크 → 면역 아레나

# 3. 디자인·영상부 (비비) — 정체성 / 연속성 / 스타일

## 3-1. 캐릭터 동일성 잠금 & 드리프트 감사
- **무엇을 하는가:** 62명 정체성 지문(얼굴 임베딩, 헤어·눈 색, 의상 토큰, 종족 특징)을 고정하고 신규 이미지를 수치 채점한다. 85점 이상 통과, 70 미만 반려·재생성. 62명×장면 히트맵 제공.
- **왜 Muse에 없는가:** 이미지 생성에 영속 임베딩 레지스트리와 수치 채점 게이트가 없다.
  - [Midjourney 일관 캐릭터](https://venturebeat.com/ai/midjourney-debuts-feature-for-generating-consistent-characters-across-multiple-gen-ai-images)
  - [ComfyUI 일관 캐릭터](https://flick.art/blog/img2img-consistent-character/comfyui)
  - [ContinuityGuard 연구](https://arxiv.org/html/2511.18701v1)
- **힌트:** Midjourney cref, ComfyUI IPAdapter, ContinuityGuard
- **개발 계획:** 지문 레지스트리 → 채점 엔진 → 자동수정 프롬프트 → 히트맵. 난이도 중상, 약 5일.
- **효과:** "이거 누구야?" 사고를 생성 단계에서 차단.
- **리스크:** 애니메이션 얼굴 임베딩 정확도 → 점수는 검수 우선순위 신호로 병행.

## 3-2. 키프레임 연속성 디렉터
- **무엇을 하는가:** 샷 경계 대조(배경·조명·시선·소품), 모핑 위험 예측과 브리지 키프레임 제안, 인비트윈 계획, 180도 축 위반 탐지.
- **왜 Muse에 없는가:** 영상 생성은 클립 단위이며 샷 간 연속성 그래프가 없다.
  - [Pika 기능 분석](https://yiha.ai/blogs/pika-labs-ai-video-generator-features-quality-and-limits)
  - [Runway Gen-4](https://polyfaced.com/product/runway-gen-4)
- **힌트:** Pika Pikaframes, Runway 프레임 연결, RIFE
- **개발 계획:** 경계 대조 → 포즈·축 검사 → 브리지 제안 → 스토리보드 UI. 난이도 상, 약 7일.
- **효과:** 순간이동·배경 교체 오류를 렌더 전에 차단.
- **리스크:** 과장 포즈에서 포즈 추정 실패 가능.

## 3-3. 스타일 게놈 랩 & 표정 시트 확장기
- **무엇을 하는가:** 스타일 게놈(팔레트, 선 굵기, 셰이딩, 색온도)을 수치화·버전 관리하고 종족별 변형을 둔다. 어긋난 자산은 게놈 기반 재생성+L UT로 이식하고, 표정 4종에서 12종 매트릭스 빈칸을 발급한다.
- **왜 Muse에 없는가:** 프롬프트 흉내만 있고 수치 게놈·드리프트 측정이 없다.
  - [Adobe Firefly Structure Reference](https://blog.adobe.com/en/publish/2024/03/26/uk-new-structure-reference-capabilities-adobe-firefly-bring-new-level-creative-control-ideation-k)
  - [Leonardo Elements](https://intercom.help/leonardo-ai/en/articles/8497988-image-guidance)
- **힌트:** Firefly 분리 제어, Leonardo Elements, Midjourney sref
- **개발 계획:** 게놈 추출 → 드리프트 감사 → 이식 → 표정 확장. 난이도 중상, 약 7일.
- **효과:** 병렬 제작에도 화풍 통일, 연기 폭 확장.
- **리스크:** 수치화는 부분 포착 → 보조 지표로 사용.

**부서 우선순위:** 동일성 잠금 → 스타일 게놈 → 연속성 디렉터

# 4. 기록·문서부 (해온) — 왜 / 빚 / 진실

## 4-1. 결정 계보 탐정
- **무엇을 하는가:** 결정을 계보 그래프로 기록한다(맥락, 탈락 대안과 이유, 수용한 단점, 유효 기간, 재검토 조건). 변경 시 superseded 링크로 잇고 재검토 조건 충족 시 재투표 안건으로 올린다.
- **왜 Muse에 없는가:** 메모리는 평평한 사실 목록으로 계보 구조가 없다.
  - [Zep vs Letta](https://graphon.ai/blog/zep-vs-letta)
  - [ADR 가이드](https://senior-stack.uz/Roadmap/Programming/code-craft/documentation/05-architecture-decision-records-adrs/interview/)
- **힌트:** Zep bi-temporal 그래프, Nygard ADR
- **개발 계획:** 스키마 → 인용 검증 추출기 → 계보 리포터 → cron 감시. 난이도 중상, 5~6세션.
- **효과:** 탈락 아이디어 재등장 낭비 방지.
- **리스크:** 추출 오류 → 인용 검증+검수, 자동 확정 금지.

## 4-2. 약속 채권 원장
- **무엇을 하는가:** 흩어진 약속을 채무자·기한·확신 등급·원문 인용으로 구조화하고, 이행 여부를 산출물 증거로 판정해 단계적 리마인드를 보낸다.
- **왜 Muse에 없는가:** tracking은 명시 등록 항목만 추적한다.
  - [Open Loops](https://devpost.com/software/open-loops-aucqir)
  - [Follow-Through](https://glama.ai/mcp/servers/ionfwsrijan/FollowThrough)
  - [Mem Agent](https://get.mem.ai/agent-use-cases/meeting-action-items)
- **힌트:** Open Loops, Follow-Through 상태 기계
- **개발 계획:** 스키마 → 스캐너 → 변경 대조 → 증거 종결 → 브리프. 난이도 중, 5세션.
- **효과:** "그거 하기로 했었는데" 소멸, 승인 병목 가시화.
- **리스크:** 완곡 표현 등급 오판 → 낮은 등급은 확인 질문으로.

## 4-3. 기억 충돌 재판소와 살아있는 변경 이력
- **무엇을 하는가:** 기록 간 모순을 사건으로 만들어 양쪽 증거를 놓고 판결·판례로 해소한다. 변경 시 "왜 바뀌었고 행동이 어떻게 달라지는가"를 기록하고 침묵 드리프트를 경보한다.
- **왜 Muse에 없는가:** 저장·검색은 강하지만 모순을 사냥해 해소하는 장치가 없다.
  - [m3 Memory](https://glama.ai/mcp/servers/skynetcmd/m3-memory)
  - [YantrikDB](https://glama.ai/mcp/servers/yantrikos/yantrikdb-server)
- **힌트:** YantrikDB, SME 오탐 필터, RuleSync
- **개발 계획:** 스냅샷·변경 이력 → 주장 추출 → 충돌 탐지 → 재판·판례 → 경보. 난이도 상, 7세션.
- **효과:** "어느 기록이 맞지?" 혼란 사전 차단.
- **리스크:** 오탐이 최대 리스크 → 고위험 속성부터 좁게 시작.

# 5. 음악·콘텐츠부 (리라)

## 5-1. Suno 프롬프트 토너먼트 아레나
- **무엇을 하는가:** 프롬프트 변형 8~16개를 생성하고 익명 블라인드 A/B 대결(최소 4초 청취)로 Elo 순위를 매긴다. 상위 프롬프트 교배·돌연변이 진화와 요소별 기여도 분석 제공.
- **왜 Muse에 없는가:** 프롬프트를 한 번 써줄 뿐 대결·Elo·진화 루프가 없다.
  - [Music Arena](https://lacuna.dev.tiptreesystems.com/work/music-arena-live-evaluation-for-text-to-music)
  - [PromptForge](https://sebdoesmedia.com/projects/prompt-playground)
- **힌트:** Music Arena, PromptForge
- **개발 계획:** Space+Python, 변형 생성 → 투표 UI → Elo → 진화. 난이도 중, 약 8일.
- **효과:** 프롬프트 감을 데이터로 축적, 크레딧 낭비 감소.
- **리스크:** Suno API 부재로 수동 업로드 필요.

## 5-2. 가사-멜로디 윤곽 스케치보드
- **무엇을 하는가:** 크레딧 사용 전 뼈대 확인 도구. 한국어 프로소디 분석, 멜로디 윤곽선 에디터+즉시 재생(Tone.js), 에너지 곡선 타임라인, Suno 태그+가이드 MIDI 내보내기.
- **왜 Muse에 없는가:** 멜로디 윤곽을 그리고 듣는 환경이 없다.
  - [Hooktheory](https://www.builderoom.com/en/product/hooktheory)
  - [AI 음악 생성기 비교](https://www.genmedialab.com/comparisons/best-ai-music-generators-2026/)
- **힌트:** Hookpad, ElevenLabs Composition Plans, Soundraw
- **개발 계획:** 프로소디 분석 → 에디터+재생 → 코드 가이드 → 내보내기. 난이도 중상, 약 9일.
- **효과:** "생성해 보니 멜로디가 이상하다" 실패 감소.
- **리스크:** 스케치는 Suno 결과와 정확히 일치하지 않음.

## 5-3. 62인 캐릭터 테마송 아이덴티티 매니저
- **무엇을 하는가:** 캐릭터별 사운드 바이블(보컬·모티프·장르·BPM·금지 요소)을 등록하고 새 곡을 librosa로 분석해 일관성 점수와 이탈 지점을 보고한다. 수정 프롬프트 자동 제안, Spotify 반응 추적.
- **왜 Muse에 없는가:** 텍스트 설정만 기억할 뿐 오디오를 분석해 캐릭터다움을 수치 검증하지 못한다.
  - [Soundverse 페르소나](https://www.soundverse.ai/blog/article/create-consistent-ai-artist-persona)
  - [ElevenMusic Vocals](https://queststudio.io/blog/elevenmusic-vocals-consistent-ai-singer)
- **힌트:** Soundverse 바이블, ElevenMusic Vocals, librosa
- **개발 계획:** 바이블 스키마 → 분석 파이프라인 → 점수 리포트 → 대시보드. 난이도 상, 약 10일.
- **효과:** 62명 테마송의 구별과 일관성 동시 확보.
- **리스크:** MFCC만으로 보컬 동일성 완전 판정 불가 → 보조 지표.

# 6. 운영·지원부 (소라) — 실행 전 / 승인 / 실행 중

## 6-1. 임무 리허설 게이트
- **무엇을 하는가:** 승인 전 격리 샌드박스 가상 실행: 드라이런, 프리모템, 교란 시나리오, A안/B안 포크 비교, 실행 하네스(체크리스트·중단 조건·복구 절차) 생성.
- **왜 Muse에 없는가:** 검수 게이트는 사후 검사이며 실행 전 시뮬레이션이 없다.
  - [Simulate Before Actuate](https://agentpatternscatalog.github.io/patterns/patterns/simulate-before-actuate.html)
  - [WorldRSI](https://worldrsi.github.io/)
- **힌트:** LangGraph 포크, Dry-Run Harness, Klein 프리모템
- **개발 계획:** 드라이런 엔진(2~3일) → 샌드박스 실행(3~5일) → 포크 비교 UI(1주).
- **효과:** 승인 시점에 실패 지점과 대안을 보고 판단.
- **리스크:** 시뮬레이터 드리프트 → 예측-실제 대조 감시.

## 6-2. 승인 피로 가드
- **무엇을 하는가:** 승인 요청마다 위험점수를 계산해 자동 통과/검토/차단으로 라우팅한다. 계획 단위 승인, 승인 지문 재검증과 만료, 피로 지표(승인율·심야 비율) 감시로 고무도장화를 경고한다.
- **왜 Muse에 없는가:** 승인 피로를 측정·관리하는 시스템이 없다.
  - [Vulnify 승인 피로](https://www.vulnify.io/blog/human-approval-without-approval-fatigue)
  - [Lyzr HITL 가이드](https://opencontroller.lyzr.com/blog/avoid-approval-fatigue-in-human-in-the-loop-agents)
- **힌트:** Vulnify 3버킷, Lyzr 피로 지표, HITL 계획 승인
- **개발 계획:** 규칙 엔진+맥락 카드(2일) → 지문·이탈 감지(2~3일) → 피로 대시보드(3일). 기존 시스템 승인을 우회하지 않는 전처리 계층.
- **효과:** 승인 횟수 감소와 판단 질 향상.
- **리스크:** 위험점수 오분류 → 보수적 초기값+샘플 검수.

## 6-3. 임무 그래프 예보관
- **무엇을 하는가:** 임무를 의존성 DAG로 모델링해 임계경로와 병목을 예보하고, 가상 실패 주입으로 영향 범위를 분류해 복구 플레이북을 사전 생성한다.
- **왜 Muse에 없는가:** 안건 트래커는 상태 추적일 뿐 의존성 계산·예보가 없다.
  - [CPM vs CCPM](https://bobamo.ca/executive-english-notes/project-management/insights/critical-path-method-cpm-vs-critical-chain-project-management-ccpm/)
  - [n8n 오류 처리](https://www.tskamath.com/error-handling-in-n8n/)
- **힌트:** CPM/CCPM, 카오스 런북, LangGraph
- **개발 계획:** 그래프+CPM(3일) → 병목 예보(4일) → 실패 주입+플레이북(1주).
- **효과:** 승인 시점에 병목 판단, 실패 시 사전 플레이북으로 복구.
- **리스크:** 초기 소요 데이터 부족 → 추정 명시+학습 갱신.

**부서 우선순위:** 승인 피로 가드 → 리허설 게이트 → 그래프 예보관

# 부대장 종합 정리

## 부서 간 시너지 (통합 개발 권장)
- 크로노포크(실행 후 포크)와 리허설 게이트(실행 전 포크)는 체크포인트 인프라 공유 가능
- ClaimGraph 주장 레지스트리는 기억 충돌 재판소, Watchtower와 기반 데이터 공유 — 레지스트리를 먼저 만들면 3개 기능이 그 위에 얹힌다
- 동일성 잠금, 스타일 게놈, 테마송 아이덴티티는 "지문 기반 일관성 검증" 공통 패턴
- 운영 3종은 mission.yaml과 임무 로그 DB 공유

## 즉시 체감 후보
1. 승인 피로 가드 (운영) — 루안 체감 가장 빠름
2. 반증 헌터 (정보) — 가장 싸고 즉시 효과
3. 블래스트 레이더 (코드) — 연쇄 파손 예방
4. 캐릭터 동일성 잠금 (디자인) — 애니메이션 제작 핵심 기반
5. Suno 프롬프트 토너먼트 (음악) — Suno 활동에 직접 연결
"""

def main():
    payload = {
        "creation_mode": "draft",
        "pages": [{
            "properties": {"title": "루루 크루 특화 기능 개발 계획서"},
            "icon": "🔭",
            "content": CONTENT,
        }],
    }
    r = subprocess.run(["/opt/hatch/bin/notion-cli", "call-tool", "--name", "notion-create-pages",
                        "--arguments-json", json.dumps(payload, ensure_ascii=False)],
                       capture_output=True, text=True)
    print(r.stdout[:3000])
    if r.stderr:
        print("STDERR:", r.stderr[:1000])

if __name__ == "__main__":
    main()
