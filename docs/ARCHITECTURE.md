# 시스템 아키텍처

고정 시나리오, 캐릭터 상태와 기억, 저장·복원을 구현하기 위한 DB 설계안이다. 사용자 기능은 [PRD](../PRD.md), 에이전트 실행 흐름은 [게임 시스템 설계](game_system.md), 미디어 형식은 [에셋 관리 구조](ASSET_MANAGEMENT.md)를 기준으로 한다.

현재 백엔드는 고정 예제 시나리오를 코드에서 읽고 `game.visual_novel_sessions`에 세션 ID, 요청 ID, `revision`, 진행 상태 JSON을 저장한다. 아래의 콘텐츠 등록과 추가 테이블은 다음 구현을 위한 설계안이다. [현재 세션 마이그레이션](../backend/migrations/versions/20261214_game_sessions.py)

## 1. 고정 시나리오와 생성 시나리오

- **고정 장면.** 제작자가 미리 장면 순서, 등장인물, 대사·내레이션, 선택지, 분기, 배경 및 BGM을 등록할 수 있다. 서버는 등록한 대사의 내용과 순서를 재생한다. 배경과 음악에 ID가 지정되어 있으면 해당 에셋을 사용한다.
- **생성 장면.** 일일 시나리오에서 생성 구간으로 지정한 장면은 기존 Director·Screenwriter·Actor 흐름을 사용한다. 배경이나 음악이 사전에 지정된 경우에는 생성된 연출보다 등록된 ID를 우선한다.
- **등록과 검증.** 제작자는 시나리오 설정과 이벤트별 장면을 초안 버전에 등록한다. 이벤트의 날짜, 순서, 조건과 캐릭터·에셋 참조를 검증한 뒤 게시한다.
- **공통 상태 처리.** 고정 대사와 생성 대사는 같은 사건 확정 경로를 거친다. 제작자가 지정한 약속 성립 같은 사건도 서버에서 해당 장면이 도달했을 때 기록하고, 실제 관찰자를 판별한 뒤 기억 저장 대상으로 보낸다.

### 시나리오 설정과 이벤트 테이블

시나리오 설정 한 버전에 여러 이벤트를 등록한다. 기존 문자열 식별자(`winter_confession`, `cafe_invitation` 등)는 `name`으로 저장하고, 각 행은 단일 UUID 기본 키(`id`)를 사용한다.

| 테이블 | 필드 | 저장 기준 |
| --- | --- | --- |
| `game.scenario_metadata` | `id`, `name`, `version`, `title`, `start_date`, `end_date`, `status` | `id`가 기본 키다. 같은 시나리오의 버전은 `name`을 공유하고 `(name, version)`은 고유하다. `version`은 양의 정수다. 시작일과 종료일은 게임 내 `DATE`이고 `start_date ≤ end_date`여야 한다. 상태는 `draft` 또는 `published`다. |
| `game.scenario_events` | `id`, `scenario_id`, `name`, `game_date`, `event_order`, `required_event_id`, `required_choice_id`, `content` | `id`가 기본 키다. `scenario_id`는 `scenario_metadata.id`를 참조하며, `(scenario_id, name)`은 고유하다. `content`는 이벤트의 연출과 순서 있는 진행 단계를 담는 `JSONB`다. |

- **날짜와 순서.** `game_date`는 필수인 `DATE`, `event_order`는 같은 날짜 안에서의 필수 양의 정수다. `(scenario_id, game_date, event_order)`는 고유하다. 게시할 때 `start_date ≤ game_date ≤ end_date`인지 검증한다.
- **실행 조건.** `required_event_id`는 앞선 `scenario_events.id`를 참조한다. `required_event_id`와 `required_choice_id`는 둘 다 비우거나 둘 다 지정한다. 비어 있으면 공통 이벤트이고, 지정하면 같은 시나리오 버전의 앞선 이벤트에서 해당 선택이 확정된 경우에만 실행한다. 게시할 때 대상 이벤트의 버전과 순서, 선택 ID를 검증한다.

### 이벤트 본문 형식

`content`에는 `mode`, 등장인물 ID, 배경 ID, BGM ID와 `steps` 배열을 둔다. 날짜·발생 순서·외래 키는 컬럼에서 관리하고, 장면마다 개수와 구성이 달라지는 대사와 선택지 요청은 JSONB에서 관리한다. 서버는 게시하기 전에 단계 형식과 에셋 참조를 검증한다.

| `steps[].type` | 처리 |
| --- | --- |
| `dialogue` | 화자, 표정, 대사를 표시한다. |
| `narration` | 내레이션을 표시한다. |
| `choice_request` | 선택지를 표시하고 플레이어 입력을 기다린다. 선택이 확정되면 배열의 다음 단계로 진행한다. |
| `generate_dialogue` | `generated` 모드에서 생성 지시로 대화 블록을 실행하고 확정한 결과를 기록한다. |

`steps`는 배열에 적힌 순서대로 실행한다. 각 `choice_request`에 이벤트 안에서 고유한 `name`을 두고, 선택지의 `id`는 해당 이벤트의 모든 선택지 요청에서 고유하게 사용한다. 서버는 현재 장면 실행 ID와 단계 위치를 저장해 재개 시 같은 대사나 선택지로 돌아갈 수 있게 한다. 선택 결과는 실행 기록에 남긴다.

### 등록 및 진행 예시

시나리오 설정 예시다. 날짜에 포함된 연도는 저장 형식을 보여주기 위한 예시다.

| `id` | `name` | `version` | `title` | `start_date` | `end_date` | `status` |
| --- | --- | --- | --- | --- | --- | --- |
| `01984000-0000-7000-8000-000000000001` | `winter_confession` | 1 | 크리스마스의 고백 | `2026-12-10` | `2026-12-25` | `published` |

이 설정에 속한 데이트 상대 선택 이벤트다. 두 대사 뒤에 선택지를 보여주고, 응답을 받은 뒤 내레이션을 이어서 표시한다.

```json
{
  "id": "01984000-0000-7000-8000-000000000002",
  "scenario_id": "01984000-0000-7000-8000-000000000001",
  "name": "cafe_invitation",
  "game_date": "2026-12-10",
  "event_order": 20,
  "required_event_id": null,
  "required_choice_id": null,
  "content": {
    "mode": "fixed",
    "character_ids": ["heroine_a", "heroine_b", "heroine_c"],
    "background_id": "cafe_023",
    "bgm_id": "romantic_piano",
    "steps": [
      {
        "type": "dialogue",
        "speaker_id": "heroine_a",
        "expression": "smile",
        "text": "전하, 창밖에 눈이 내려요."
      },
      {
        "type": "dialogue",
        "speaker_id": "heroine_b",
        "text": "다음에도 이렇게 모이면 좋겠어요."
      },
      {
        "type": "choice_request",
        "name": "pick_date",
        "prompt": "누구에게 다음 만남을 제안할까요?",
        "choices": [
          {"id": "invite_heroine_a", "label": "A에게 제안한다"},
          {"id": "invite_heroine_b", "label": "B에게 제안한다"},
          {"id": "invite_heroine_c", "label": "C에게 제안한다"}
        ]
      },
      {
        "type": "narration",
        "text": "황태자는 조심스럽게 다음 만남을 제안했다."
      }
    ]
  }
}
```

| 게임 내 날짜 | 순서 | 이벤트 이름(`name`) | 장면 | 실행 조건 |
| --- | --- | --- | --- | --- |
| 12월 10일 | 10 | `cafe_opening` | 카페 오프닝 | 공통 |
| 12월 10일 | 20 | `cafe_invitation` | 데이트 상대 선택 | 공통 |
| 12월 12일 | 10 | `date_a` | A와 데이트 | `cafe_invitation`에서 `invite_heroine_a` 확정 |
| 12월 12일 | 20 | `date_b` | B와 데이트 | `cafe_invitation`에서 `invite_heroine_b` 확정 |
| 12월 12일 | 30 | `date_c` | C와 데이트 | `cafe_invitation`에서 `invite_heroine_c` 확정 |
| 12월 25일 | 10 | `christmas_confession` | 크리스마스 고백 | 공통 |

서버는 선택한 버전의 이벤트를 `(game_date, event_order)` 순으로 읽는다. 현재 장면에서 플레이어의 선택을 기다리는 동안 다음 이벤트로 이동하지 않는다. A를 선택하면 12월 12일의 A 데이트만 진행하고, 나머지 데이트를 건너뛰어 12월 25일 공통 고백 장면으로 이어간다.

게시된 버전의 콘텐츠는 고정한다. 수정할 때는 새 `id`와 다음 `version`으로 초안을 만든다. 새 게임은 선택한 게시 버전의 `scenario_metadata.id`를 `scenario_id`로 저장한다. 이어하기와 스냅샷 복원은 저장 당시의 `scenario_id`와 단계 위치를 사용하고, 확정된 대사와 선택 결과를 복구한다.

## 2. 캐릭터 상태와 기억

| 상태 | 저장과 갱신 |
| --- | --- |
| 정체성 | 이름, 성격, 말투는 버전이 붙은 캐릭터 프로필에서 읽는다. 새로 드러난 취향은 출처가 있는 관찰이나 개인 기억으로 저장한다. |
| 현재 감정 | 세션과 캐릭터별로 종류, 강도, 계기 사건을 저장한다. 검증된 발화 또는 장면 전환과 함께 갱신하고, 감정 완화는 게임 시스템 설계를 따른다. 화면에 보이는 표정은 발화의 `expression`으로 따로 기록한다. |
| 비공개 호감도 | 캐릭터별로 유지하며 플레이어 선택의 반응 블록을 분석한 결과를 엔진이 검증한 뒤 반영한다. 초기값·범위·계산식과 엔딩 임계값은 미정이다. |
| 최근 관찰 | 캐릭터가 직접 보거나 들었거나 전달받은 확정 사건을 사건 기록에서 찾는다. 장기 기억이 만들어지기 전에도 최근 관찰을 다음 발화에 사용할 수 있다. |
| 장기 기억 | 중요한 사건을 캐릭터 관점으로 저장한다. 확인된 사실(`known_fact`), 개인 해석(`interpretation`), 출처 사건(`event_id`), 중요도와 필요한 경우 당시 감정을 남긴다. |

### 관찰과 기억 저장

1. **사건 확정.** 서버가 대사, 선택 결과, 약속의 성립·이행·불이행을 검증하고 사건 ID와 세션 내 순번을 부여한다. 화면에 표시할 대사와 캐릭터가 실제로 관찰할 수 있는 사건의 범위를 함께 확정한다.
2. **관찰자 기록.** 당사자와 목격자는 자기 관점에서 같은 사건을 관찰한다. 나중에 전해 들은 캐릭터는 별도의 전달 사건을 관찰한다. 예를 들어 C가 B에게서 소식을 들었다면, C에게 확인된 사실은 “B가 약속이 있었다고 말했다”이다. 약속의 실제 상태는 원래 사건 기록을 따른다.
3. **기억 확정.** 대화 블록이 끝나고 저장 조건을 충족하면 Memory Manager가 관찰자마다 기억을 만든다. 서버는 세션, 캐릭터, 출처 사건, 관찰 권한을 확인한다. 같은 세션·캐릭터·사건의 기억은 한 번만 기록하고 실패한 저장은 재시도할 수 있도록 남긴다.
4. **회상.** Actor가 다음 발화를 만들 때 자신의 최근 관찰과 관련 장기 기억을 읽는다. 조회는 현재 세션과 해당 캐릭터 범위에서 수행한다. 비공개 호감도와 개인 해석은 서버에 두고, 플레이어에게는 확정된 대사와 공개 사건을 보여준다.

예를 들어 A와의 약속에 플레이어가 나타나지 않았다면, A는 “약속이 이행되지 않았다”는 사실을 기억하고 “이유를 듣고 싶다”는 해석을 따로 갖는다. 이를 본 B는 목격한 범위에서 기억을 만들고, 현장에 없던 C는 누군가에게 전달받은 시점부터 그 내용을 안다.

### 성찰 확장안

필요하면 중요 사건이나 처리할 관찰이 쌓였을 때 캐릭터가 여러 기억을 종합해 현재 감정과 상대에 대한 인식을 제안할 수 있다. 실행을 시작할 때 마지막 성공 순번 이후부터 현재 마지막 관찰 순번까지를 처리 범위로 고정한다. 예를 들어 9번까지 처리한 상태에서 11번까지 관찰이 있으면 이번에는 10번과 11번을 처리하고, 처리 중 도착한 12번은 이후에 다룬다. 과거 기억을 근거로 사용했다면 그 출처도 결과에 연결한다.

성공 시 처리 범위, 근거 사건 ID, 결과, 검증을 통과한 상태 변경을 함께 기록한다. 실패 시 범위는 미처리로 남긴다. 실행 시점과 중요도 기준은 미정이며, 호감도 갱신은 기존의 선택 분석 흐름을 따른다.

## 3. DB 구조 예시

이 표의 이름과 필드는 논리 설계안이다. PostgreSQL을 기준으로 하며, 기존 세션 데이터의 진행 상태 JSON을 읽을 수 있게 유지한다.

| 저장 대상 | 키와 주요 필드 | 저장 기준 |
| --- | --- | --- |
| `visual_novel_sessions` | `id`, `client_request_id`, `revision`, `scenario_id`, `state` | 기존 테이블을 확장한다. `scenario_id`는 선택한 게시 버전의 `scenario_metadata.id`를 참조한다. 현재 장면 실행 ID, `steps` 내 위치, 게임 내 날짜는 진행 상태에 둔다. |
| `scene_runs` | `(session_id, scene_run_id)`, `scenario_event_id`, `source`, `background_id`, `bgm_id` | `scenario_event_id`는 원본 `scenario_events.id`를 참조한다. 실제로 실행된 장면과 확정된 연출을 기록한다. |
| `game_events` | `(session_id, event_id)`, `sequence`, `scene_run_id`, `type`, `payload` | 확정 대사, 제시한 선택지, 플레이어 선택과 사건 결과를 순서대로 저장한다. 결정 지점은 콘텐츠 ID와 실행 인스턴스를 구분해 같은 결정에 선택이 두 번 적용되는 것을 막는다. |
| `event_observers` | `(session_id, event_id, character_id)`, `observation_type` | 확정 사건을 캐릭터가 경험했는지, 목격했는지, 전달받았는지 기록한다. |
| `character_states` | `(session_id, character_id)`, `profile_id`, `emotion_kind`, `emotion_intensity`, `trigger_event_id`, `hidden_affection` | 현재 감정과 관계 값을 읽는 기준이다. 호감도 정책이 정해질 때까지 기본값과 범위를 고정하지 않는다. |
| `character_memories` | `(session_id, character_id, event_id)`, `known_fact`, `interpretation`, `importance`, `emotion_at_event` | 캐릭터가 관찰한 사건만 참조한다. 사건의 관찰자 기록을 외래 키로 참조해 다른 캐릭터나 세션의 사건을 잘못 연결하지 않게 한다. |
| `save_snapshots` | `snapshot_id`, `session_id`, `source_revision`, `scenario_id`, `saved_at`, `payload` | `scenario_id`로 저장 시점의 시나리오 버전을 고정한다. 진행 위치, 확정 대사와 선택지, 사건·관찰자, 캐릭터 상태, 기억 및 미처리 후속 작업을 함께 보존한다. |

`scenario_events`에는 제작자가 등록한 이벤트 정의를 저장한다. `scene_runs`와 `game_events`에는 세션에서 실제로 실행된 장면과 발생한 사건을 저장한다. 캐릭터 관찰과 기억은 실제로 발생한 사건을 참조한다.

확정 대사·사건과 즉시 반영할 캐릭터 상태는 진행 위치 및 `revision`과 함께 커밋한다. 플레이어 선택 분석과 기억 추출을 별도로 처리할 경우, 미처리 항목을 원인 선택 또는 사건 ID에 연결한다. 같은 작업을 다시 수행해도 이미 적용한 관계 변화나 기억이 중복되지 않게 한다.

이어하기는 마지막으로 커밋된 상태를 읽는다. 스냅샷은 저장한 시점의 상태를 복원한다. 이 설계안에서는 스냅샷을 새 세션으로 복원해 저장 이후의 진행 기록을 보존한다. 사건과 캐릭터 상태는 새 세션 범위로 옮기고, 저장 시점에 남아 있던 후속 작업만 이어서 처리한다. 소리와 대사창 투명도 같은 설정은 게임 스냅샷과 별도로 유지한다.

**구현 전에 남은 결정**은 호감도 정책, 성찰 적용 시점, 기억 검색 방식, 스냅샷 보존 개수다. 우선 기존 카페 장면을 고정 콘텐츠로 읽고, 약속을 직접 겪은 A와 목격한 B의 기억이 따로 저장되며 C에게는 노출되지 않는 흐름을 기준으로 DB를 설계한다.
