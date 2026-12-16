# 시스템 아키텍처

고정 시나리오, 캐릭터 상태와 기억, 저장·복원의 DB 설계다. 사용자 기능은 [PRD](PRD.md), 에이전트 실행 흐름은 [게임 시스템 설계](game_system.md), 구현 도구는 [기술 스택](DEVELOPMENT.md#기술-스택), 미디어 형식은 [에셋 관리 구조](ASSET_MANAGEMENT.md)를 기준으로 한다.

백엔드는 계정별 진행 위치와 게시 시나리오 버전을 저장한다. 고정 시나리오의 공개 사건, 캐릭터 상태와 관찰·기억도 같은 세션에 기록한다. 실행 중 생성하는 시나리오와 에이전트 호출 모니터는 아래의 설계에 포함된다. [게임 API](DEVELOPMENT.md#게임-api)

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
| `game.scenario_events` | `id`, `scenario_id`, `name`, `game_date`, `event_order`, `required_event_id`, `required_choice_name`, `content` | `id`가 기본 키다. `scenario_id`는 `scenario_metadata.id`를 참조하며, `(scenario_id, name)`은 고유하다. `content`는 이벤트의 연출과 순서 있는 진행 단계를 담는 `JSONB`다. |

- **날짜와 순서.** `game_date`는 필수인 `DATE`, `event_order`는 같은 날짜 안에서의 필수 양의 정수다. `(scenario_id, game_date, event_order)`는 고유하다. 게시할 때 `start_date ≤ game_date ≤ end_date`인지 검증한다.
- **실행 조건.** `required_event_id`는 앞선 `scenario_events.id`를 참조한다. `required_event_id`와 `required_choice_name`은 둘 다 비우거나 둘 다 지정한다. 비어 있으면 공통 이벤트이고, 지정하면 같은 시나리오 버전의 앞선 이벤트에서 해당 선택이 확정된 경우에만 실행한다. 게시할 때 대상 이벤트의 버전과 순서, 선택 이름을 검증한다.

### 이벤트 본문 형식

`content`에는 `mode`, 등장인물 ID, 배경 ID, BGM ID와 `steps` 배열을 둔다. 날짜·발생 순서·외래 키는 컬럼에서 관리하고, 장면마다 개수와 구성이 달라지는 대사와 선택지 요청은 JSONB에서 관리한다. 서버는 게시하기 전에 단계 형식과 에셋 참조를 검증한다.

| `steps[].type` | 처리 |
| --- | --- |
| `dialogue` | 화자, 표정, 대사를 표시한다. |
| `narration` | 내레이션을 표시한다. |
| `choice_request` | 선택지를 표시하고 플레이어 입력을 기다린다. 선택이 확정되면 배열의 다음 단계로 진행한다. |
| `generate_dialogue` | `generated` 모드에서 생성 지시로 대화 블록을 실행하고 확정한 결과를 기록한다. |

`steps`는 배열에 적힌 순서대로 실행한다. 각 `choice_request`에 이벤트 안에서 고유한 `name`을 두고, 선택지의 `name`은 해당 이벤트의 모든 선택지 요청에서 고유하게 사용한다. 서버는 현재 장면 실행 ID와 단계 위치를 저장해 재개 시 같은 대사나 선택지로 돌아갈 수 있게 한다. 선택 결과는 실행 기록에 남긴다.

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
  "required_choice_name": null,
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
          {"name": "invite_heroine_a", "label": "A에게 제안한다"},
          {"name": "invite_heroine_b", "label": "B에게 제안한다"},
          {"name": "invite_heroine_c", "label": "C에게 제안한다"}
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
| 비공개 호감도 | 캐릭터마다 0에서 시작하고 누적 점수는 -2~10으로 제한한다(최대치에 닿으면 더 오르지 않는다). 게시된 변화량이나 엔진 검증을 통과한 생성 장면 제안을 반영한다. 커플 엔딩 기준은 8 이상이다. |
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

## 3. DB 스키마 기준

### 현재 구현과 신규 스키마

최초 세션 마이그레이션은 `visual_novel_sessions`의 `id UUID`, `client_request_id UUID UNIQUE`, `revision INTEGER`, `state JSON`으로 시작했다. 데모 세션은 `state`에 `step`, `invited_character_id`, `confession_target_id`를 저장하며, 뒤의 두 값은 현재 데모에서 사용하는 문자열 캐릭터 이름이다. 기존 세이브의 읽기 형식을 유지한다.

아래는 신규 기능에 적용할 스키마다. **모든 테이블의 PK는 `id UUID` 한 컬럼이며 모든 FK도 UUID**다. 신규 ID는 애플리케이션에서 UUIDv4를 발급한다. 복합 `UNIQUE`는 이름·순번·중복 적용을 제한하는 데 사용한다. `name`은 제작자용 문자열, `title`과 `label`은 표시 문구다. 기존 카탈로그의 문자열 `background_id`, `bgm_id`, `character_id`는 외부 콘텐츠 키다. DB 컬럼에서 이를 참조하는 경우 `background_name`, `bgm_name`, 캐릭터 `name`으로 표기한다. JSON의 기존 API 필드 `choice_id`는 제작자용 선택 키를 받는 호환 필드로 유지하고, 신규 저장 스키마에서는 `choice_name`으로 구분한다.

| 의미 | PostgreSQL | 로컬 SQLite |
| --- | --- | --- |
| PK·FK·요청 식별자 | `UUID` | SQLAlchemy `Uuid`가 직렬화하는 32자리 문자열 |
| 게임 내 날짜 | `DATE` | SQLAlchemy `Date`가 저장하는 ISO 날짜 문자열 |
| 실제 저장 시각 | `TIMESTAMPTZ` | UTC 오프셋이 포함된 ISO 8601 문자열 |
| 버전·순서·리비전 | `INTEGER` | `INTEGER` |
| 상태·이벤트 본문·스냅샷 | `JSONB` | SQLAlchemy `JSON` |
| 이름·표시 문구·상태 코드 | `TEXT` | `TEXT` |
| 평가 수치 | `NUMERIC` | SQLAlchemy `Numeric`. 정확한 수치와 제약은 PostgreSQL에서도 확인한다. |

SQLite 연결마다 외래 키 검사를 활성화한다. 로컬 호환 형식과 별개로 운영 스키마는 [PostgreSQL 타입](https://www.postgresql.org/docs/17/datatype.html)을 기준으로 하고, SQLite 저장 방식은 [SQLite 타입 문서](https://www.sqlite.org/datatype3.html)를 참고한다.

### 컬럼 명세

`필수`는 `NOT NULL`이다. 기본값이 `없음`인 컬럼은 요청 또는 서버에서 명시적으로 채운다. `UUID 발급`과 `현재 UTC`는 애플리케이션이 생성한다.

| 테이블 | 컬럼 | PostgreSQL 타입 | NULL | 기본값 | 키·의미 |
| --- | --- | --- | --- | --- | --- |
| `accounts` | `id` | UUID | 불가 | UUID 발급 | PK, 플레이어 계정 |
| | `email` | TEXT | 불가 | 없음 | 앞뒤 공백을 제거하고 소문자로 정규화한 이메일. UNIQUE |
| | `password_hash` | TEXT | 불가 | 없음 | Argon2id로 해시한 비밀번호 |
| | `created_at` | TIMESTAMPTZ | 불가 | 현재 UTC | 가입 시각 |
| `scenario_metadata` | `id` | UUID | 불가 | UUID 발급 | PK, 게시 버전 한 건 |
| | `name`, `title` | TEXT | 불가 | 없음 | 제작자용 이름, 표시 제목 |
| | `version` | INTEGER | 불가 | 없음 | 양수, `UNIQUE(name, version)` |
| | `start_date`, `end_date` | DATE | 불가 | 없음 | 시작일 ≤ 종료일 |
| | `status` | TEXT | 불가 | `draft` | `draft` 또는 `published` |
| `scenario_events` | `id` | UUID | 불가 | UUID 발급 | PK |
| | `scenario_id` | UUID | 불가 | 없음 | FK → `scenario_metadata.id` |
| | `name` | TEXT | 불가 | 없음 | `UNIQUE(scenario_id, name)` |
| | `game_date`, `event_order` | DATE, INTEGER | 불가 | 없음 | 순서 양수, `UNIQUE(scenario_id, game_date, event_order)` |
| | `required_event_id`, `required_choice_name` | UUID, TEXT | 허용 | 없음 | 이벤트 ID는 자기 테이블의 FK. 두 값은 함께 지정하거나 함께 비운다. |
| | `content` | JSONB | 불가 | 없음 | 순서 있는 `steps`, 고정 대사·선택 요청·생성 지시·에셋 키 |

**진행 기록**

| 테이블 | 컬럼 | PostgreSQL 타입 | NULL | 기본값 | 키·의미 |
| --- | --- | --- | --- | --- | --- |
| `visual_novel_sessions` | `id` | UUID | 불가 | UUID 발급 | 기존 PK |
| | `account_id` | UUID | 신규 세션 불가 | 없음 | FK → `accounts.id`. 기존 데모 세션은 전환 기간에만 NULL 허용 |
| | `client_request_id` | UUID | 불가 | 없음 | 계정 도입 시 `UNIQUE(account_id, client_request_id)`로 전환 |
| | `revision` | INTEGER | 불가 | `0` | 기존 초기값을 앱에서 적용 |
| | `scenario_id` | UUID | 허용 | 없음 | FK → `scenario_metadata.id`. 기존 데모 세이브만 비어 있을 수 있다. |
| | `state` | JSONB | 불가 | 없음 | 대사·선택지 커서, 레거시 진행 값 |
| | `updated_at` | TIMESTAMPTZ | 이전 세이브 허용 | 현재 UTC | 마지막 확정 지점의 시각 |
| `scene_runs` | `id` | UUID | 불가 | UUID 발급 | PK, 실행된 장면 한 건 |
| | `session_id`, `scenario_event_id` | UUID | 불가 | 없음 | 각각 세션 및 시나리오 이벤트 FK. 이벤트는 세션의 고정 버전에 속해야 한다. |
| | `background_name`, `bgm_name` | TEXT | 허용 | 없음 | 실제 사용한 에셋 카탈로그 키 |
| `game_events` | `id` | UUID | 불가 | UUID 발급 | PK, 실행 중 확정된 사건 |
| | `session_id`, `scene_run_id` | UUID | 불가 | 없음 | 세션 FK와 같은 세션의 장면 실행 FK |
| | `sequence` | INTEGER | 불가 | 없음 | 양수, `UNIQUE(session_id, sequence)` |
| | `type`, `payload` | TEXT, JSONB | 불가 | 없음 | 발화·선택 요청·선택 확정·사건 결과의 종류와 내용 |
| | `decision_event_id` | UUID | 허용 | 없음 | 선택 확정에서만 사용. 같은 세션의 선택 요청 사건 FK, UNIQUE로 중복 확정 방지 |
| | `reported_event_id` | UUID | 허용 | 없음 | 전달 사건이 인용하는 같은 세션의 원본 사건 FK |

**캐릭터 상태와 저장**

| 테이블 | 컬럼 | PostgreSQL 타입 | NULL | 기본값 | 키·의미 |
| --- | --- | --- | --- | --- | --- |
| `character_states` | `id` | UUID | 불가 | UUID 발급 | PK |
| | `session_id`, `name` | UUID, TEXT | 불가 | 없음 | 세션 FK, `UNIQUE(session_id, name)`. 캐릭터 카탈로그 이름 |
| | `emotion_kind`, `emotion_intensity` | TEXT, INTEGER | 불가 | `neutral`, `0` | 평온 0, 기타 감정 1~3 |
| | `trigger_event_id` | UUID | 허용 | 없음 | 같은 세션의 사건 FK. 캐릭터의 관찰 권한을 검증한다. |
| | `hidden_affection` | NUMERIC | 허용 | 앱에서 0으로 초기화 | 기존 `NULL`은 0으로 읽고 변경 시 -2~10으로 제한한다. |
| `event_observers` | `id` | UUID | 불가 | UUID 발급 | PK |
| | `session_id`, `event_id`, `character_state_id` | UUID | 불가 | 없음 | 세션 FK. 사건과 캐릭터는 같은 세션이어야 하며 `(session_id, event_id, character_state_id)`는 고유 |
| | `observation_type` | TEXT | 불가 | 없음 | 직접 경험, 목격, 전달 중 하나 |
| `character_memories` | `id` | UUID | 불가 | UUID 발급 | PK |
| | `observer_id` | UUID | 불가 | 없음 | FK → `event_observers.id`, UNIQUE. 소유자와 출처 사건을 관찰 기록으로 확인 |
| | `known_fact` | TEXT | 불가 | 없음 | 캐릭터가 확인하거나 전해 들은 사실 |
| | `interpretation`, `emotion_at_event`, `importance` | TEXT, JSONB, NUMERIC | 허용 | 없음 | 개인 해석, 당시 감정, 평가한 경우 0~1의 중요도 |
| `save_snapshots` | `id` | UUID | 불가 | UUID 발급 | PK |
| | `session_id`, `scenario_id` | UUID | 불가 | 없음 | 원본 세션 및 저장한 시나리오 버전 FK |
| | `source_revision`, `saved_at` | INTEGER, TIMESTAMPTZ | 불가 | 없음, 현재 UTC | 저장 기준 리비전과 저장 시각 |
| | `payload` | JSONB | 불가 | 없음 | 확정된 진행 위치, 사건, 관찰자, 캐릭터 상태, 기억 및 미처리 작업 |

같은 세션을 강제하는 참조에는 대상 테이블의 `UNIQUE(session_id, id)`와 복합 FK `(session_id, 대상_id)`를 사용한다. 복합 FK도 구성 컬럼은 모두 UUID이고 대상 테이블의 PK는 `id` 하나다. 같은 시나리오 버전인지, 실행 조건이 앞선 이벤트인지, 트리거 사건을 캐릭터가 관찰했는지는 게시 또는 상태 반영 시 서버가 확인한다.

### 회원가입과 계정별 플레이

가입은 이메일과 비밀번호를 받는다. 서버는 이메일 형식을 검증한 뒤 정규화된 이메일의 중복을 검사한다. [OWASP 비밀번호 저장 지침](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#argon2id)에 따라 비밀번호는 사용자별 솔트가 포함된 Argon2id 해시로 저장한다. 이메일 인증이나 메일 발송은 지원 범위에서 제외한다.

로그인 성공 시 JWT `sub`에 계정 UUID를 넣는다. 서버는 검증된 토큰에서 `account_id`를 읽고, 새 게임 세션의 소유자로 저장한다. 이어하기·장면 진행·선택 제출·스냅샷 작업은 본인 소유 세션으로 제한한다. 스냅샷의 소유자는 원본 세션을 통해 확인하고, 복원한 새 세션도 같은 계정에 연결한다.

계정 전환 마이그레이션에서는 기존 데모 데이터를 보존하고 소유자가 없는 세션을 계정 조회 범위에서 제외한다. 데모용 고정 키로 발급한 토큰은 계정 세션에 접근할 수 없다.

### 참조 예시와 적용 순서

카페 시나리오 버전의 `scenario_metadata.id`를 `scenario_events.scenario_id`가 참조한다. A가 약속하는 장면을 실행하면 `scene_runs.scenario_event_id`가 해당 이벤트 정의를, `game_events.scene_run_id`가 그 장면 실행을 가리킨다. A와 B의 `event_observers.event_id`는 같은 확정 사건 UUID를 가리키고, 각각의 `character_memories.observer_id`는 자신의 관찰 UUID를 가리킨다. C에게는 관찰 행이나 기억 행이 생기지 않는다. [위 이벤트 본문 예시](#등록-및-진행-예시)의 `steps`처럼 대사·선택 요청·이후 내레이션을 순서대로 처리한다.

1. 기존 Alembic 리비전은 보존한다. 새 리비전으로 시나리오 테이블과 nullable 세션 FK부터 추가한다. 기존 데모 세이브는 현재 경로로 읽고, 신규 시나리오 세션에는 게시 버전 UUID를 저장한다.
2. 장면·사건·관찰·상태·기억 테이블을 추가한 뒤 런타임을 연결한다. 대사 확정과 진행 커서는 리비전 갱신과 함께 커밋한다. 기존 `state`를 PostgreSQL JSONB로 옮길 때는 별도 마이그레이션으로 변환 전후의 읽기 호환성을 확인한다.
3. 스냅샷은 저장 당시 버전과 확정 데이터를 보존한다. 새 세션으로 복원할 때는 세션 소유 행에 새 UUID를 발급하고 내부 참조를 함께 치환한다. 시나리오 원본 FK는 그대로 참조하고 이미 처리한 선택과 기억을 다시 적용하지 않는다.

성찰 적용 시점, 기억 검색 인덱스, 스냅샷 보존 개수는 이후 확정한다.

## 4. 개발용 에이전트 호출 모니터

개발 중 게임을 실행하면서 어떤 에이전트가 어떤 이유로 호출됐는지 바로 확인할 수 있도록 플레이 화면에 개발용 패널을 추가한다. 선택한 게임 세션의 호출만 시간순으로 표시한다.

| 항목 | 설계 |
| --- | --- |
| 호출 기록 | 백엔드가 실제 호출을 보내기 직전에 시작 이벤트를 발행하고, 응답 또는 예외가 돌아오면 성공이나 실패 이벤트를 발행한다. 재시도는 시도 번호로 구분한다. |
| 패널 표시 | 호출 ID, 에이전트 이름, 장면·대화 블록 ID, 호출 목적과 입력 요약, 시작 시각, 상태, 소요 시간을 표시한다. 실패 시에는 오류 코드와 요약을 표시한다. |
| 실시간 전달 | 개발용 `GET /api/dev/sessions/{session_id}/agent-calls`는 SSE(`text/event-stream`)로 이벤트를 보낸다. 패널은 `fetch` 요청에 기존 Bearer 토큰을 붙여 응답 스트림을 읽고, 호출 ID를 기준으로 같은 행의 상태를 갱신한다. |
| 환경 제한 | 프런트엔드는 개발 모드에서만 패널을 노출한다. 백엔드는 명시적으로 `APP_ENV=development`일 때만 개발용 스트림 경로를 등록한다. 운영 환경에서는 패널과 스트림을 제공하지 않는다. |

패널에는 API 키, 토큰, 원본 프롬프트, 비공개 기억 대신 호출 목적과 필요한 입력 요약을 표시한다. 모니터 이벤트는 게임 상태와 스냅샷에서 분리하며, 패널이 닫히거나 스트림 연결이 끊겨도 게임과 에이전트 호출은 계속 진행한다.
