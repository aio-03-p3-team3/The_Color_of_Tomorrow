# 멀티에이전트 연애 시뮬레이션 게임

**LangGraph 시스템 설계 | v1.2**

## 한눈에 보는 요약

- **역할 분리:** Director가 일일 계획과 대화 블록을 정하고, Screenwriter가 장면을 구체화하며, Character Agents가 각자의 성격과 기억에 따라 연기한다.
- **대화 진행:** Director는 블록 시작 때 한 번 지시한다. 블록 안에서는 캐릭터가 다음 화자를 제안하고 규칙 기반 Dialogue Router가 검증하므로, 발화마다 감독을 다시 호출하지 않는다.
- **플레이어 선택:** 지정된 결정 지점에서 보통 선택지 3개를 제공한다. 선택 반응 블록이 끝난 뒤 Analysis가 한 번 호감도 변화와 기억 중요도를 제안하며, 엔진 검증 후 상태를 확정한다.
- **캐릭터 상태:** 현재 감정은 다음 대사와 행동에, 비공개 호감도는 장기 관계와 엔딩에 반영한다. 기억은 캐릭터가 직접 겪거나 전달받은 사건을 자기 관점에서 저장한다.
- **진행과 엔딩:** 시간·턴·필수 사건·재시도는 규칙 기반 엔진이 관리한다. 12월 25일 선택과 비공개 호감도 임계값으로 엔딩을 판정한다.
- **구현 전 확정할 항목:** 장면 연장량, 게임 내 시간 계산, 자산 검색의 실패 처리 등이 남아 있다.

### 핵심 플레이 루프

```mermaid
flowchart LR
    A[일일 시나리오 계획 및 검증] --> B[장면 실행: 감독 지시별 복수 발화 블록]
    B --> C[선택지: 플레이어 개입]
    C --> D[관계 변화 및 기억·상태 반영]
    D --> E[다음 장면 또는 날짜]
    E --> A
```

반정형 시나리오로 일일 목표와 필수 사건을 유지하되, 실제 대사와 캐릭터 행동은 LLM이 생성한다. 선택의 결과와 장기 기억이 이후 장면에 반영된다.

## 01. 시스템 구성과 책임

5개 역할 유형과 규칙 기반 게임 엔진을 분리한다. 캐릭터 A/B/C는 동일한 Actor 구조를 사용하되 각각 독립된 페르소나와 기억을 가진다.

| 구성 요소 | 주요 책임 | 호출 조건 |
| --- | --- | --- |
| Director Agent | 일일 계획, 장면 목표·제한, 대화 블록별 참여자·최초 발화자·목표·턴 예산 결정, 선택지 승인, 배경/BGM 연출 의도 | 일일 시작, 블록 계획 및 다음 행동 결정, 긴급 보고 (발화별 호출 없음) |
| Screenwriter Agent | 반정형 장면 구체화, 환경·사건 묘사, 선택지 3개 작성 | 계획 구체화 및 환경/장면 생성 필요 시 |
| Character Agents A/B/C | 개인 성격·동기·호감도·기억 기반 대사와 행동, 다음 발화자·블록 종료 제안, 시나리오 적합성 검증 | 사전 검증 및 대화 블록의 발화 차례 도달 시 |
| Recording & Analysis Agent | 플레이어 선택 및 반응 분석, 호감도 변화 제안, 기억 중요도 판단 | 플레이어가 선택지를 선택한 경우에만 |
| Memory Manager | 관찰자별 기억 검색·추출·검증·저장·필요 시 요약 | 검색은 Actor 실행 전, 추출·저장은 중요 사건만 |
| Dialogue Router | 캐릭터의 다음 발화자 제안 검증·선택, 블록 종료 조건 검사 | 블록 내부의 규칙 기반 노드 (LLM 호출 없음) |
| 게임 엔진 / State Manager | 규칙 검사, 상태 확정, 시간·일정 관리, 리소스 재생, 엔딩 판정 | 결정론적 노드 / 각 확정 사건 |

### 설계 원칙

Director는 서사와 대화 블록의 진행 방향을 결정하고, Screenwriter는 콘텐츠를 작성하며, Character는 연기한다. Director의 한 번의 지시로 여러 캐릭터가 순차적으로 대화를 주고받으며, 각 발화 후에는 감독을 재호출하지 않고 Character가 다음 발화자를 제안하며 Dialogue Router가 검증·실행한다. 별도의 라우팅 LLM 에이전트는 두지 않는다. Analysis는 선택 결과를 해석하지만 직접 호감도를 변경하지 않는다. Memory Manager는 기억의 관리자이며 캐릭터는 기억의 소유자다.

시나리오/캐릭터 생성 결과는 제안으로 취급한다. 시스템 검증을 거쳐 확정된 결과만 GameState와 사용자 화면에 반영한다. 일반 대화 기록 및 필수 사건 검사는 Analysis 호출 없이 게임 엔진에서 처리한다.

## 03. 일일 시나리오 및 장면 구성

Director가 그날 진행할 장면을 정하고 Screenwriter가 생성 구간의 반정형 시나리오를 구체화한다. 미리 작성한 고정 장면은 등록된 대사, 분기, 배경 및 BGM으로 진행한다. 장면 등록과 DB 저장 방식은 [시스템 아키텍처](ARCHITECTURE.md#1-고정-시나리오와-생성-시나리오)를 참고한다.

```mermaid
flowchart TD
    A[Director: 일일 계획] --> B[Screenwriter: 장면 및 선택지 작성]
    B --> C[시스템 및 캐릭터 검증]
    C --> D{승인?}
    D -->|예| E[장면 실행]
    D -->|아니오| F{R1 수정 횟수}
    F -->|2회 미만| A
    F -->|한도 초과| G[검증된 기본 장면]
    G --> E
```

### 장면 스키마

| 필드 | 설명 / 예시 |
| --- | --- |
| scene_id / setting | cafe_01 / 겨울 저녁 카페 |
| characters / motivations | A, B / A는 진심 확인, B는 자신의 마음 탐색 |
| objective / required_events | 서로의 취향 파악 / 다음 만남에 대한 대화 |
| decision_points / choices | 지정된 개입 조건 / 일반 선택지 3개 |
| turn_limit / time_limit | 최대 발화 턴과 게임 내 장면 시간 제한 |
| dialogue_blocks | 실행 중 Director가 구성하는 복수 발화 단위. 블록 목표, 참여자, 최초 발화자, 턴 예산, 중단 조건 |
| exit_conditions / branches | 필수 사건 완료 또는 제한 도달 / 관계에 따른 분기 |
| direction / constraints | 분위기, 배경·음악 요구사항 / 세계관·캐릭터 제약 |

시스템 검증은 일정 중복, 참여자, 필수 필드, 선택지 개수, 등록된 자산 및 제한값 등 객관적 규칙을 검사한다. Character 검증은 행동 개연성에 집중한다. 기본 시나리오 역시 규칙 검증을 통과해야 한다.

## 04. 장면 실행 및 동적 라우팅

Director는 매 발화마다 호출되는 것이 아니라 **대화 블록(Dialogue Block)** 단위로 호출된다. 장면은 여러 대화 블록으로 이루어지며, 한 블록 안에서는 Director가 지정한 캐릭터들이 복수의 대사와 행동을 주고받는다. 각 캐릭터는 앞선 발화까지 반영한 최신 상태를 읽고 대사와 다음 발화자를 함께 제안한다. Director는 참여자와 최초 발화자를 지정하되 이후 발화 순서는 고정하지 않는다. Dialogue Router가 제안을 검증하여 다음 Actor를 선택한다. 기본 블록은 3~6회 발화로 설정하고, 장면 잔여 예산 및 조기 종료 조건에 따라 더 짧게 실행할 수 있다.

### 4.1 전체 장면 실행 그래프 (상위 StateGraph)

```mermaid
flowchart TD
    D[Director: 다음 대화 블록 또는 행동 결정] --> R{Action Router}
    R -->|대화 블록| B[Dialogue Block 서브그래프]
    R -->|환경 및 사건| S[Screenwriter]
    R -->|지정된 결정 지점| P[Player HITL: 선택지 3개]
    R -->|종료 후보| CH{진행 검사}
    P --> PV[선택 검증 및 기록]
    PV --> D
    B --> Q{미분석 플레이어 선택의 반응 블록인가?}
    Q -->|예| AN[Analysis: 선택 결과 분석 1회]
    AN --> AV[관계 변경 검증 및 확정]
    AV --> M[Memory Router]
    Q -->|아니오| M
    S --> SV[환경 및 사건 검증·확정]
    SV --> M
    M -->|저장 조건 충족| MM[Memory Manager]
    M -->|일반 사건| CH
    MM --> CH
    CH -->|장면 지속 또는 R3| D
    CH -->|종료| END[다음 장면 또는 일정]
    classDef agent fill:#dceafa,stroke:#3b82b6,color:#17324d
    classDef control fill:#fff0d6,stroke:#c68a2b,color:#573b0d
    classDef memory fill:#eee5fa,stroke:#8962b5,color:#4c2878
    class D,S,AN agent
    class R,P,Q,AV,CH,SV control
    class M,MM memory
```

환경 사건은 검증·확정 후 화면에 출력한다. 대화 블록 안에서는 발화마다 화면을 갱신한다. Director가 지정된 결정 지점을 실행할 때만 플레이어 입력을 기다린다. 긴급 상황이나 결정 지점, 장면 종료 조건은 블록이 아직 남아 있더라도 실행을 중단할 수 있다.

### 4.2 대화 블록 내부 그래프 (Dialogue Block 서브그래프)

```mermaid
flowchart TD
    IN[Director: 블록 목표·참여자·최초 발화자·턴 예산] --> NEXT{Dialogue Router}
    NEXT -->|A 선택| MR[선택된 캐릭터의 현재 상태·개인 기억·최근 대화 조회]
    NEXT -->|B 선택| MR
    NEXT -->|C 선택| MR
    NEXT -->|유효한 화자 없음| OUT[블록 종료 및 상위 그래프 복귀]
    MR --> A[선택된 Character Agent A/B/C]
    A --> H[대사·행동·감정 변화·다음 발화자·종료 제안]
    H --> V{대사 및 행동 검증}
    V -->|통과| C[발화 확정 및 GameState·이력 갱신]
    V -->|실패| RET{재시도 가능?}
    RET -->|예| A
    RET -->|아니오| OUT
    C --> UI[게임 화면 출력]
    UI --> CHECK{블록 종료 조건 검사}
    CHECK -->|계속: 다음 화자 제안 검증| NEXT
    CHECK -->|목표 완료·턴 소진·유효한 종료 제안| OUT
    CHECK -->|결정 지점·R3·장면 한도| OUT
    OUT --> DONE[블록 결과·확정 사건·종료 사유 반환]
    classDef agent fill:#dceafa,stroke:#3b82b6,color:#17324d
    classDef control fill:#fff0d6,stroke:#c68a2b,color:#573b0d
    classDef memory fill:#eee5fa,stroke:#8962b5,color:#4c2878
    class A agent
    class NEXT,V,RET,C,CHECK,OUT control
    class MR memory
```

블록 내부에는 별도의 라우팅 LLM이 없다. Director는 블록 수준의 서사와 참여 범위를 결정하고, Character는 다음 발화자를 제안하며, 결정론적 Dialogue Router가 실행 대상을 선택한다. 최초 발화는 Director의 지정값을 사용하고 이후 발화는 직전 Character의 `next_speaker` 제안을 사용한다. 기본 실행은 순차적이며, 앞선 캐릭터의 확정 발화를 읽어야 하므로 대사 생성을 무조건 병렬 처리하지 않는다.

Dialogue Router는 제안된 화자가 블록의 참여자이며 현재 발화 가능한 상태인지, 연속 발화 제한 및 장면·블록 예산을 위반하지 않는지 검증한다. 제안이 부적합하면 유효한 다른 참여자 중 규칙에 따른 대체 화자를 선택한다. 유효한 후보가 없으면 블록을 종료하고 Director에게 반환한다. 대체 화자 선택의 동률 처리와 구체적인 연속 발화 제한은 구현 설정으로 확정한다. `end_block`은 종료 제안이며, 시스템이 종료 조건을 검사한 후 확정한다. 플레이어 개입, R3, 장면 한도 등 강제 중단 조건이 화자 제안보다 우선한다.

| 블록 요소 | 역할 |
| --- | --- |
| `block_id` | 대화 블록 고유 식별자 |
| `objective` / `guidance` | 대화 목표 및 연기 방향 |
| `participants` / `first_speaker` | Director가 정한 참여 가능 캐릭터와 최초 발화자 |
| `next_speaker` / `end_block` | 직전 Character의 다음 발화자 및 종료 제안; Dialogue Router가 검증 |
| `max_turns` | 기본 3~6회 발화 범위에서 Director가 설정. 장면의 남은 턴 이하이며 마무리 예산을 고려 |
| `stop_conditions` | 목표 완료, 결정 지점, 긴급 상황, 장면 제한 등 |
| `choice_id` | 플레이어 선택에 대한 반응 블록일 경우 연결할 선택 ID |
| `block_result` | 확정된 발화·사건, 사용 턴 수, 종료 사유 |

### 4.3 감독 재호출과 플레이어 개입

- 정상적인 블록 내부 발화: Director를 재호출하지 않는다. 다음 캐릭터가 최신 대화 이력과 개인 기억을 바탕으로 연기한다.
- 블록 목표 달성, 유효한 발화자 부재 또는 블록 한도 도달: Director가 다음 블록이나 행동을 결정한다.
- 지정된 결정 지점 도달: 블록을 종료하고 후처리한 뒤 플레이어 선택을 대기한다. 일반 결정 지점에서는 정확히 세 가지 선택지를 제공한다.
- R3 긴급 상황, 시나리오 위반, 예정된 화자 발화 불가: 블록의 추가 발화를 중단하고 Director에게 재계획을 요청한다. 장면의 80% 제한 도달도 블록 내부에서 확인하며, 마무리 턴을 확보한다.

Director는 장면의 남은 예산을 넘는 블록을 생성할 수 없다. 블록당 기본 발화 횟수는 3~6회로 확정하며, 이는 초기 운영 설정이다. 목표 달성이나 결정 지점 등으로 조기 종료할 수 있다. 발화 실패 재시도 한도는 별도로 설정한다.

### 4.4 플레이어 선택 후 분석 단위

`interrupt()`로 지정된 결정 지점에서 대기한 후 선택 ID를 검증하고 기록한다. Director는 선택에 대한 복수 발화 반응 블록을 생성한다. Analysis는 **선택 하나에 대한 반응 블록 전체를 대상으로 한 번** 호출하며, 각 캐릭터 발화마다 호출하지 않는다. 블록이 조기 중단되어도 이미 확정된 선택과 반응을 대상으로 후처리하고 같은 선택을 중복 분석하지 않는다. R2 재분석은 별도의 제한적 예외다.

일반 NPC 대화 블록에서는 Analysis를 호출하지 않는다. 시스템은 발화마다 대화 기록, 턴 수, 필수 사건, 일정 등 객관적인 진행 상태를 확정한다. 호감도 변화는 플레이어 선택에 대한 분석을 통해 제안하며, 검증 후 관계 상태를 갱신한다.

호감도는 세션과 캐릭터별로 `0`에서 시작하며 누적값을 `-2~10`으로 제한한다. 작은 변화는 `±1`, 관계에 분명한 영향은 `±2`로 잡고 정수 단위로 조정한다. 생성 장면의 모델 제안은 선택·반응의 관찰 범위와 근거 사건을 검증한 뒤 `-2~2` 안에서 반영한다. `±3`까지의 큰 변화는 게시된 선택이나 필수 사건에 지정한다. 작성자가 선택 점수를 지정한 경우 해당 값으로 반영한다.

## 05. 관계 분석과 장기 기억

Analysis는 플레이어 선택에만 반응한다. 기억 저장 판단은 선택 결과의 중요도와 모든 확정 사건에 적용되는 필수 저장 규칙을 결합한다. 블록 내부의 확정 사건은 기록하고 저장 후보를 누적하며, 블록 종료 후 Memory Router가 조건을 검사한다. 중요한 사건이 없는 블록에서는 기억 추출 LLM을 호출하지 않는다. 같은 블록의 후속 캐릭터는 최신 대화 이력을 통해 방금 발생한 사건을 참조하므로 장기 기억 저장 전에도 자연스럽게 반응할 수 있다.

```mermaid
flowchart TD
    A[블록 종료 후 확정 사건 및 상태] --> R{Memory Router}
    R -->|중요도 0.7 이상 또는 필수 사건| B
    R -->|일반 사건| N[후처리 완료]
    subgraph MM[Memory Manager]
        B[사건 관찰자 식별] --> C[캐릭터별 관점에서 기억 추출]
        C --> V[사실·권한·중복 검증 및 저장]
    end
    V --> DB[(캐릭터별 장기 기억)]
    V --> N
```

| 사건 유형 | 장기 기억 처리 |
| --- | --- |
| 플레이어 선택 | Analysis가 중요도(0~1) 제안. 0.7 이상 또는 필수 사건이면 저장 |
| 일반 NPC 대화 | LLM 분석 생략. 필수 사건 규칙이 충족될 때만 저장 |
| 필수 사건 | 약속 성립, 확정된 관계 변화, 시나리오 필수 사건 등은 점수와 무관하게 저장 |
| 장면 종료 | 필요한 경우에만 기억 요약·통합. 매 장면 무조건 LLM 호출하지 않음 |

### 캐릭터별 기억 범위

예: 플레이어가 A에게 데이트를 신청했고 B가 그 장면을 목격했다면, A는 자신이 받은 제안을, B는 목격한 제안을 기억한다. 현장에 없고 전달받지도 못한 C에게는 해당 기억을 저장하지 않는다. 감정적 해석은 확인된 사실과 구분한다.

Actor 실행 전에는 캐릭터 ID, 현재 장면, 최근 대화로 개인 기억을 검색하고 관련 기억만 프롬프트에 제공한다. 검색은 DB/RAG 노드로 수행하며 기억 추출 LLM 호출과 구분한다. 0.7은 초기 설정값이다.

## 06. 게임 상태 및 연출 자산 관리

GameState는 게임의 권위 있는 상태이며, Memory Store는 캐릭터의 장기 기억을 저장한다. 체크포인트는 실행 중단 및 복구에 사용한다.

| 저장 영역 | 핵심 데이터 |
| --- | --- |
| GameState | date, scene_id, scene_plan, scene_turn, game_clock, required_events, decision_point, choice_id |
| `GameState.characters[character_id]` | 캐릭터별 프로필 참조, `emotion`, `hidden_affection`, 일정, `date_count` |
| history / events | 확정된 대사·행동·사건 ID, 관찰자, 선택 기록 |
| routing / control | next_action, active_block, participants, current_speaker, next_speaker, end_block, block_turn, choice_id, analysis_status, pending_memory_events, retry_count, extension_used |
| Memory Store | save_id + character_id 범위의 기억, 사건 ID, 사실, 주관적 해석, 중요도, 검색 인덱스 |
| Checkpointer | thread_id별 그래프 실행 상태 및 사용자 입력 대기 지점 |

### 6.1 캐릭터 상태 구조

A/B/C는 같은 구조를 쓰고, 각 세이브에서 자신의 감정·플레이어에 대한 호감도·기억을 따로 갖는다. Actor를 호출할 때 해당 캐릭터의 프로필, 현재 상태, 장면 목표, 해당 캐릭터가 알 수 있는 최근 사건과 관련 기억을 전달한다.

| 상태 | 저장 위치 | 대화와 게임 진행에 쓰는 곳 |
| --- | --- | --- |
| 성격·기본 동기 (`profile_id`) | `GameState`의 프로필 참조 | 같은 사건에도 캐릭터마다 다른 말투와 반응을 보이게 한다. 장면별 목표는 장면 계획에서 읽는다. |
| 현재 감정 (`emotion`) | `GameState` | 당장의 말투와 행동에 반영한다. 감정 종류, 강도, 계기 사건 ID를 갖는다. |
| 비공개 호감도 (`hidden_affection`) | `GameState` | 플레이어에 대한 누적 관계다. 선택에 대한 Analysis 제안을 검증해 갱신하고 엔딩 판정에 사용한다. |
| 최근 경험 | 확정 대화·사건 이력 | 장기 기억에 저장하기 전에도 자신이 보거나 들은 사건을 바로 참조한다. |
| 장기 기억 | `Memory Store` | 이전 장면의 중요한 약속이나 갈등을 이후 대화에서 떠올린다. |

### 6.2 감정의 변경과 지속

- **표현 방식.** 첫 구현에서는 대표 감정 하나를 사용한다. 종류는 `neutral`(평온), `happy`(기쁨), `curious`(호기심), `uneasy`(불안), `sad`(슬픔), `angry`(화남)로 시작한다. 평온은 강도 0, 나머지는 1~3으로 표현한다. 새 게임은 `neutral` 0에서 시작한다.
- **변경 조건.** Actor는 대사·행동과 함께 자기 감정의 새 종류와 강도를 선택적으로 제안한다. 제안에는 현재 캐릭터가 관찰했거나 전달받은 사건의 `trigger_event_id`가 필요하다. 엔진은 사건 접근 권한과 값 범위를 검사해 발화 확정 시 자기 감정만 갱신한다. 제안이 없거나 감정 제안만 유효하지 않으면 해당 감정을 유지한다. 발화 자체가 검증에 실패하면 관련 상태를 반영하지 않는다.
- **지속과 완화.** 같은 장면의 다음 블록은 직전 감정을 이어받는다. 같은 날짜에 새 장면으로 넘어가면 강도를 한 단계 줄이고, 0이면 `neutral`로 바꾼다. 날짜가 바뀌면 `neutral` 0으로 시작한다. 완화는 장면·날짜 전환이 확정될 때 한 번 적용한다. 이후 과거 사건을 다시 떠올리더라도 실제 감정 변화는 현재 장면에서 해당 기억이 언급되거나 관련 사건이 일어났을 때 제안한다.
- **화면과 관계.** 화면에는 확정된 발화의 표정(`expression`)을 보여준다. 캐릭터는 내면 감정과 다른 표정을 지을 수 있다. 호감도는 플레이어 선택 분석 후 기존 규칙에 따라 갱신한다. 잠깐 화가 나더라도 호감도는 선택 분석에서 관계 변화가 확인될 때만 바뀐다.

### 6.3 기억의 저장과 회상

1. **관찰 기록.** 엔진이 사건을 확정하면서 실제로 보거나 들은 캐릭터를 기록한다. 플레이어 선택은 장면에서 표현된 말이나 행동을 통해 캐릭터에게 알려진다. 다른 캐릭터가 나중에 이야기해 주면, 듣는 캐릭터는 새 전달 사건을 근거로 누가 무엇을 말했다는 사실을 기억한다.
2. **장기 기억 저장.** 블록이 끝나면 중요도 0.7 이상인 선택 관련 사건과 필수 저장 사건을 관찰자별로 저장한다. 환경·사건 노드에도 같은 기준을 적용한다. 기억에는 `event_id`, `known_fact`(알게 된 사실), `interpretation`(개인 해석), `importance`를 저장한다. 해당 사건을 계기로 확정된 본인의 감정이 있으면 `emotion_at_event`를 함께 저장할 수 있다. 장기 기억의 당시 감정은 이후 현재 감정이 완화되어도 유지된다.
3. **회상.** Actor 호출 전에 `save_id`와 `character_id`로 접근 범위를 제한하고 장면·최근 대화와 관련 있는 장기 기억을 조회한다. 초기에는 관련성 순으로 최대 3개를 전달하고, 관련성이 같으면 중요도와 최신순으로 정렬한다. 조회에 실패하면 이번 발화는 현재 상태와 접근 가능한 최근 이력으로 진행한다.
4. **저장과 재개.** 장기 기억의 고유 키는 `(save_id, character_id, event_id)`다. 일시적인 저장 실패는 미완료로 남겨 재개 시 같은 키로 재시도한다. 확정 발화나 선택을 재개할 때는 이미 적용한 감정·호감도 변경을 다시 적용하지 않는다.

예를 들어 플레이어가 카페에서 A에게 데이트를 신청하면, A는 자기 발화에서 기쁨 2를 제안하고 B는 자기 발화에서 호기심 1을 제안할 수 있다. 약속이 성립하면 A는 자신이 한 약속을, B는 직접 들은 약속을 기억한다. 자리에 없던 C의 상태와 기억은 이 사건으로 바뀌지 않는다. 다음 날 A는 평온한 상태에서 시작해도 약속을 기억해 먼저 이야기를 꺼낼 수 있다.

### 배경·음악 리소스 검색

```mermaid
flowchart LR
    A[Director: 연출 의도] --> B[Asset Retriever: 장소·시간·분위기 필터]
    DB[(자산 메타데이터 및 검색 인덱스)] --> B
    B --> C[유사도 검색 및 후보 랭킹]
    C --> D[Game Engine: 배경 표시 및 BGM 재생]
```

Director는 수백~수천 개의 파일 목록을 직접 입력받지 않고 장소, 계절, 시간대, 분위기 등 연출 의도를 출력한다. Asset Retriever가 메타데이터 필터와 의미 검색으로 후보를 좁히고 등록된 asset_id를 선택한다.

```json
{
  "location": "cafe",
  "time": "evening",
  "season": "winter",
  "mood": ["warm", "romantic"]
}
```

검색 결과 예시:

```json
{
  "background_id": "cafe_023",
  "bgm_id": "romantic_piano"
}
```

장면 또는 연출 의도가 변경될 때만 검색하고 결과는 캐싱한다. 일반 대화 중에는 기존 배경/BGM을 유지한다. 적합한 자산이 없으면 등록된 기본 자산을 사용하는 방안을 적용할 수 있다.

## 07. 진행 제약, 피드백 및 엔딩

게임 진행 제어는 LLM의 서사 판단과 별도로 시스템에서 시간, 턴 수, 검증 결과를 관리한다.

### 장면 및 날짜 진행

블록 안에서도 각 발화 확정 직후 장면 제한의 80% 도달 여부를 검사한다. 도달하면 진행 중 블록을 종료하고 목표 및 필수 사건 완료 여부를 검사한다. 완료되면 2~3턴 내 마무리하고, 필요하면 한 번만 연장을 허용한다. 마무리 턴은 제한 예산 내에서 확보한다. 최대 연장량은 별도로 설정해야 한다.

일정이 모두 끝나면 다음 날짜로 전환한다. 일일 보고서 대신 일일 상태 스냅샷을 저장하는 방안이 제안되어 있다. 별도 보고서 채택 여부와 정확한 게임 내 시간 계산은 최종 확인 대상이다.

| 규칙 | 트리거 | 처리 |
| --- | --- | --- |
| R1 | 시나리오 불일치 | Director/Screenwriter 수정 최대 2회; 실패 시 검증된 기본 시나리오 |
| R2 | 선택 분석 결과 불일치 | 재분석 최대 2회; 실패 시 호감도 변경 보류 등 안전한 처리 필요 |
| R3 | 급격한 호감도 하락, 일정 충돌, 진행 지연 | Director 즉시 보고. 일반 대화에서도 시스템이 일정/지연 감지 |
| R4 | 확정 상태 변경 | 공유 GameState 동기화. 각 에이전트는 권한 내 최신 상태 참조 |

### 12월 25일 엔딩

최종 결정 지점만 일반 3개 선택지 규칙의 예외로 A/B/C에게 고백하기 또는 고백하지 않기, 총 4개 선택지를 제공한다.

| 최종 선택 및 조건 | 결과 |
| --- | --- |
| 선택 캐릭터의 고백 직전 비공개 호감도 ≥ 50 | 커플 엔딩 |
| 선택 캐릭터의 고백 직전 비공개 호감도 \< 50 | 싱글 엔딩 — 거절 |
| 고백하지 않음 | 싱글 엔딩 — 자발적 선택 |

프롤로그 v2에서는 선택한 데이트 상대에게 초대 `+2`와 약속 이행 `+3`을 한 번씩 반영한다(v2 게시 당시 값은 `+20`, `+30`). 커플 기준은 8 이상이라 이 두 사건만으로는 커플이 되지 않는다. 마지막 고백 선택은 그때까지 쌓인 점수에 따라 결과를 결정한다. 기존 저장은 세션에 고정된 시나리오 버전의 엔딩 규칙으로 진행된다.

## 08. LangGraph 구현 명세 및 Handoff

StateGraph의 노드와 조건부 엣지로 실행을 구성하고, 에이전트 호출은 구조화된 입력·출력 스키마로 연결한다.

| 노드 / 서브그래프 | 입력 → 출력 / 실행 제어 |
| --- | --- |
| plan_day / write_scene / validate_scene | 현재 날짜·관계 → 일일 계획·장면 → R1 검증 |
| director / action_router | 확정 상태 → 다음 대화 블록 또는 행동, 참여자·최초 발화자·목표·턴 예산 → 조건부 엣지 |
| dialogue_block (서브그래프) | dialogue_router → retrieve_memory → actor → validate_utterance → commit_utterance → render → block_check (반복 또는 상위 복귀) |
| dialogue_router / block_check | 최초 발화자 또는 Character의 다음 발화자 제안 → 규칙 기반 실행 대상 선택 / 블록 중단 여부 결정 |
| retrieve_memory / actor / screenwriter | 캐릭터 상태·개인 기억·최근 이력 → 대사·행동·감정 변화·다음 화자 제안 / 환경 컨텍스트 → 환경 사건 제안 |
| wait_for_choice / analyze_choice | interrupt() → Command(resume=선택) → Director 반응 블록 → 블록 종료 후 선택 단위 분석 |
| validate / commit / memory_router | 발화·사건 및 분석 제안 검사 → 상태 확정 → 블록 후처리 시 저장 조건 검사 |
| memory_manager / render / progress_check | 필요 시 기억 저장; 발화별 화면 출력·제한 검사, 블록 종료 후 장면·날짜 판단 |
| ending / checkpoint | 최종 선택과 호감도 비교 / thread_id로 중단·재개 |

### Handoff 예시: 플레이어의 데이트 신청 선택

**Director → 대화 블록 실행 지시**

```json
{
  "next_action": "run_dialogue_block",
  "block_id": "block_023",
  "scene_id": "cafe_01",
  "objective": "데이트 신청에 대한 A와 B의 반응 진행",
  "participants": ["heroine_a", "heroine_b"],
  "first_speaker": "heroine_a",
  "guidance": "현재 성격과 관계에 맞추어 서로의 발언에 반응",
  "max_turns": 3,
  "stop_conditions": ["decision_point", "urgent_event", "scene_limit", "objective_complete"],
  "choice_id": "invite_date"
}
```

Director를 한 번 호출하여 대화 목표, 참여자, 최초 발화자 A를 전달한다. 이후 발화자는 Character의 제안에 따라 동적으로 결정된다. 발화마다 GameState를 갱신하며, 블록 종료 후 선택 분석 및 기억 후처리를 수행한다. 이 예시의 3턴은 기본 범위(3~6회) 내에서 선택한 최대 발화 수다.

**Character → Dialogue Router: 발화 및 다음 화자 제안**

```json
{
  "block_id": "block_023",
  "speaker": "heroine_a",
  "dialogue": "좋아, 토요일에 만날까?",
  "action": "미소를 짓는다",
  "expression": "smile",
  "emotion_proposal": {
    "kind": "happy",
    "intensity": 2,
    "trigger_event_id": "event_022"
  },
  "next_speaker": "heroine_b",
  "end_block": false
}
```

`event_022`는 A가 들은 플레이어의 데이트 신청 사건이다. 엔진이 발화와 감정 제안을 검증해 확정하면 A의 현재 감정이 기쁨 2로 바뀌며 화면에는 미소를 표시한다. 엔진은 블록 종료 조건을 먼저 검사한 뒤 `next_speaker`가 유효하면 해당 Actor를 호출한다.

**Analysis → 상태 변경 제안**

```json
{
  "choice_id": "invite_date",
  "affection_delta_proposal": {"heroine_a": 5},
  "memory_importance": 0.85,
  "event_id": "event_023",
  "reason": "데이트 약속이 성립함"
}
```

위 JSON들은 Director의 블록 실행 지시, Character의 발화·다음 화자 제안, Analysis의 상태 변경 제안 예시다. 수치 +5 및 사건 ID는 설명용이며 공식 호감도 규칙이 아니다. GameState 검증을 통과한 사건만 Memory Manager에 전달한다.

### 추가 확정 항목

장면 제한 및 연장량, 대화 블록의 동적 턴 예산 세부 정책, 일일 보고서 여부, 게임 내 시간 계산, 자산 검색의 세부 기술·실패 처리.

설계 참조: ProTriPlay(역할 분리), AdaMARP(동적 발화자 라우팅), LangGraph(StateGraph 및 HITL).

## 09. 실행 사례: 데이트 약속

예시 상황: 12월 10일 저녁 카페에서 A와 B가 함께 등장한다. 일일 시나리오에는 다음 만남에 관한 대화가 필수 사건으로 정의되어 있다.

| 단계 | 실행 주체 | 처리 결과 |
| --- | --- | --- |
| 01 | Director / Screenwriter | 카페 장면 구성 및 선택지 작성, 캐릭터와 시스템 검증 통과 |
| 02 | Asset Retriever / 엔진 | 겨울 저녁 카페 배경 및 BGM 선택·재생 |
| 03 | Director → Dialogue Block | 감독 지시 1회로 A부터 일반 대화 시작. Character의 제안에 따라 예를 들어 A → B → A로 진행. 각 발화는 최신 이력을 반영. Analysis 호출 없음 |
| 04 | Player HITL | 결정 지점 도달. 3개 선택지 중 데이트 신청 선택 |
| 05 | Director → Dialogue Block | 선택 반응 블록 지시 1회. A가 수락 후 B를 제안하고, B가 반응 후 A를 제안하여 A가 답변. 각 발화 검증·확정·출력. 감독 재호출 없음 |
| 06 | Analysis → 게임 엔진 | 반응 블록 종료 후 1회 분석. A의 호감도 증가와 기억 중요도 0.85 제안. 검증 후 관계 상태 확정 |
| 07 | Memory Router → Manager | 약속 성립은 필수 기억 사건. A와 B의 관점별 기억만 저장 |
| 08 | 진행 검사 → Director | 다음 대화 블록 또는 마무리 판단. C의 기억은 변경되지 않음 |

### 복수 발화 블록의 실제 실행 시퀀스

```mermaid
sequenceDiagram
    participant D as Director
    participant G as Dialogue Block / Engine
    participant A as Character A
    participant B as Character B
    participant N as Analysis
    participant M as Memory Manager
    D->>G: 블록 지시 1회 (참여자 A/B, 최초 A, 최대 3턴)
    G->>A: 목표 + 최근 이력 + 개인 기억
    A-->>G: 좋아, 토요일에 만날까? / next_speaker B
    Note over G: 검증·확정·출력, B 선택
    G->>B: 목표 + A의 최신 발화 + 개인 기억
    B-->>G: 둘이서만 만나는 거야? / next_speaker A
    Note over G: 검증·확정·출력, A 선택
    G->>A: 목표 + B의 최신 발화 + 개인 기억
    A-->>G: 응, 이번에는 둘이 가기로 했어. / end_block true
    Note over G: 검증·확정·출력, 블록 종료
    G->>N: 플레이어 선택과 반응 블록 전체
    N-->>G: 호감도·기억 중요도 제안
    Note over G: 관계 검증·확정, Memory Router
    G->>M: 중요 사건만 기억 저장
    M-->>G: 저장 완료
    G->>D: 블록 결과 및 최신 GameState
```

위 세 번의 Actor 호출 중 Director는 다시 실행되지 않는다. 다음 발화자는 Character가 제안하고 Dialogue Router가 규칙으로 검증한다. A → B → A는 사전 고정 순서가 아니라 예시에서 선택된 실행 경로다. 중단 조건이 충족되면 턴 예산이 남아 있어도 상위 그래프로 돌아간다.

### 확정된 사건 → Memory Manager

```json
{
  "operation": "update",
  "event_id": "event_023",
  "scene_id": "cafe_01",
  "event_type": "date_promise",
  "observers": ["heroine_a", "heroine_b"],
  "importance": 0.85,
  "mandatory": true
}
```

이 예시에서는 일반 대화에서 Analysis가 실행되지 않으며, 플레이어 선택 후에만 실행된다. 메모리 저장은 확정 사건이 중요도 조건을 만족하거나 필수 사건인 경우에만 수행한다. 다음 날 A 또는 B가 데이트 약속을 언급할 때 해당 개인 기억이 검색된다.

위 날짜, 장면, 사건 ID 및 수치는 시스템 설명용 예시다.

---

**v1.1 변경 사항:** Director의 실행 단위를 단일 발화에서 복수 발화 대화 블록으로 변경. 블록 서브그래프, 중단·재계획 조건, 선택 단위 Analysis 및 블록 종료 후 기억 처리 명세를 추가했다.

**v1.2 변경 사항:** Dialogue Block 구조 확정. Director는 블록당 한 번 지시하고 참여자와 최초 발화자를 지정한다. 블록 내 후속 발화는 Character의 제안과 규칙 기반 Dialogue Router로 동적 선택한다. 기본 발화 수는 3~6회이며 조기 종료를 허용한다. 고정 발화 큐를 제거하고 GameState, LangGraph 노드, Handoff JSON, 실행 시퀀스를 변경했다. 대체 화자의 우선순위·연속 발화 제한·재시도 정책 등 세부 설정은 구현 전 추가 확정한다.

## 10. 감독 지시서와 연출 에이전트

생성 장면은 `prepare_scene → stage_scene → opening_dialogue → … → analyze_choice` 순서로 실행한다.

- **감독(`prepare_scene`)** 은 `backend/app/content/director_guide.md`를 system 프롬프트 앞에 붙여 장면을 계획하고, 결과를 `SceneDirective`(감독 지시서)로 묶는다. 지시서에는 `request_id`(장면 실행 ID), 장면 ID, 게임 날짜, 목표·연출 지침, 등장인물, 턴 한도, 필수 사건, 도입 내레이션, 멈춤 지점과 선택지 3개, 연출 정보가 들어간다.
- **연출 에이전트(`stage_scene`)** 는 지시서와 등록된 배경·BGM·표정 목록만 받아 배경, BGM, 인물별 첫 표정과 행동 지문을 고른다. 등록되지 않은 ID와 출연하지 않는 인물은 버리고, 작성자가 지정한 배경·BGM이 있으면 그 값을 우선한다. 응답이 형식에 맞지 않으면 감독 초안의 연출을 그대로 쓴다.
- **캐릭터 에이전트** 는 대사 한 줄마다 등록된 표정과 행동을 직접 제안한다. 대화 블록 요청(`DialogueBlockInput`)에 같은 `request_id`가 실린다.
- **기록 에이전트(`analyze_choice`)** 는 같은 `request_id`가 실린 `AnalysisInput`으로 선택과 반응을 분석한다.

서버 로그에서 `director handoff request_id=…`, `staging request_id=…` 줄로 한 장면의 전달 과정을 따라갈 수 있다.

## 11. 감독의 한 장면 앞서 쓰기

자유 대화(생성 장면)는 게임이 끝날 때까지 감독이 한 장면 앞서 써 둔다.

- 플레이어가 한 걸음 진행할 때마다(새 게임, advance, 선택) 서버는 커밋 뒤 `Timeline.next_marker`로 다음 생성 장면을 찾고, 백그라운드 스레드에서 감독(`prepare_scene`)과 연출(`stage_scene`)만 실행한다(`GeneratedSceneGraph.direct`). 결과는 `generated_scene_work`에 그 장면의 `request_id`로 저장하고, 작성 당시 출연 인물의 호감도를 `basis`로 함께 남긴다.
- 그 장면에 들어갈 때는 방금 끝난 장면의 기록 보고(호감도 변화)와 고정 선택지의 호감도 변화를 반영한 현재 점수와 `basis`를 비교한다. 모든 출연 인물의 차이가 2 미만이고 커플 기준(8) 위아래가 같으면 미리 쓴 지시서를 그대로 쓰고, 아니면 감독이 다시 쓴다. 대사(캐릭터 에이전트)는 들어간 뒤에 현재 점수로 생성한다.
- 아직 쓰는 중이면 그 결과를 기다려서 쓴다. 미리 쓰기가 실패해도 기존처럼 들어갈 때 생성하므로 게임은 멈추지 않는다.
- 로그: `director prefetch ready`, `director prefetch reused`, `director prefetch stale`.

시나리오 v4(`20261225_first_meetings`)부터 12/2 트랙(달리)과 12/3 과외(도희) 첫 만남이 생성 장면이다. 12/1 장면을 읽는 동안 12/2 장면이, 12/2 장면을 하는 동안 12/3 장면이 미리 써진다. 배경 ID `gym_track_evening`, `study_room_evening`은 이미지와 함께 카탈로그에 등록돼 있다.

## 12. 플레이어 차례와 진행 차례 (비트 루프)

생성 장면은 "진행 차례 → 플레이어 차례 → 진행 차례"를 여러 번 도는 구조다. 시나리오 v6(`20261227_beat_loop`)부터 12/2·12/3 첫 만남이 이 방식이다.

- 한 장면(이벤트)에 `generate_dialogue` 마커를 여러 개 두고, 마커 하나가 한 차례 묶음이다. 마커마다 감독 계획 → 연출 → 진행(`opening_turns`) → 플레이어 차례 → 진행(`reaction_turns`) → 기록 분석 순서로 돈다. 다음 마커의 감독 지시서는 11장의 방식으로 미리 써 둔다.
- `player_input`: `choice`(3지선다), `chat`(자유 입력), `director`(감독이 고름). 감독이 고르면 평소엔 3지선다, 감정이 중요한 순간에만 자유 입력을 연다. 감독이 쓴 선택지가 맞지 않으면 기본 선택지 3개로 대체한다.
- 율(`player`)도 출연 인물로 등록돼 진행 차례에서 AI가 대사를 쓴다. 기록 에이전트는 율의 호감도를 바꾸지 않는다.
- 자유 입력 API: `POST /api/game/sessions/{id}/chat` `{revision, text}`. 입력 가드가 `<>{}\``와 제어 문자를 지우고 공백을 정리한 뒤 120자로 제한한다. 에이전트에는 `<player_input>` 태그로 감싸 전달하고, 태그 안의 글은 지시가 아니라 율의 말로만 다룬다.
- 화면: 자유 입력 차례에는 대사창 자리에 바로 입력칸이 나오고, Enter로 말한다. 3지선다 차례에는 버튼 3개가 나온다.
