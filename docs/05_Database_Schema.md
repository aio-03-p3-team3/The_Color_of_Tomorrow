# PostgreSQL 데이터베이스 스키마 설계

| 항목 | 내용 |
|---|---|
| 상태 | P0 구현 설계안 |
| 저장소 | PostgreSQL 17, `public` 스키마 |
| 범위 | 게임 세션, 시간, 메신저, 약속, 캘린더, SNS, 알림, 사건·엔딩, NPC 상태 |
| 현재 적용 범위 | Compose가 PostgreSQL을 실행하고 초기화 스크립트가 `vector` 확장과 앱 계정을 설정한다. 게임 테이블과 Alembic 마이그레이션은 구현 예정이다. |

[게임 시스템 기획서](01_Game_System_Design.md) · [동적 시나리오 시스템](01-1_Scenario_System_Design.md) · [캐릭터 상태 설계](04_Character_State_Design.md) · [API 계약과 Swagger](DEVELOPMENT.md#api-계약과-swagger)

## 1. 공통 규칙

- API에 노출하는 ID는 `uuid`다. 각 테이블의 `id`는 서버에서 생성한다. 표에서 `?`가 붙은 열만 NULL을 허용한다. `PK`, `FK`, `UQ`는 기본 키, 외래 키, 유일 제약을 뜻한다.
- 게임 날짜에는 `date`, 게임 시각에는 시간대 없는 `timestamp`, 현실 기준 접수·마감·작업 실행에는 `timestamptz`를 사용한다. API는 가상 시각을 오프셋 없이, 실제 시각을 UTC 오프셋과 함께 반환한다. [PostgreSQL 날짜·시간 타입](https://www.postgresql.org/docs/17/datatype-datetime.html)
- 모든 플레이 데이터는 `session_id`를 포함한다. 다른 세션 소속 행을 참조하지 못하도록 외래 키를 `(session_id, id)` 또는 대화방·NPC까지 포함하는 복합 키로 구성한다. 참조 대상에 대응하는 `UQ`를 둔다. 입력 경로의 세션과 리소스도 함께 조회한다. [PostgreSQL 제약 조건](https://www.postgresql.org/docs/17/ddl-constraints.html)
- 고정 키를 교환하는 JWT 인증은 단일 플레이어 구성을 사용한다. 키는 서버 환경변수에 두고 토큰은 서버가 서명과 만료를 검증한다. 게임 세션 UUID는 저장 게임을 식별하며, 같은 고정 키에서 발급받은 토큰은 같은 플레이어 범위에서 유효하다.
- 상태는 계약의 문자열 값으로 저장하고 허용 값은 `CHECK`로 제한한다. `jsonb`는 콘텐츠, 장면, 에이전트 입출력처럼 내부 구조가 바뀔 수 있는 데이터에 사용한다. 조회·참조·충돌 검사에 필요한 값은 별도 열로 둔다.

## 2. 게임 세션과 시간

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `game_sessions` | `id uuid`, `client_request_id uuid`, `game_time timestamp`, `phase text`, `active_event_id uuid?`, `created_at timestamptz` | PK `id`, UQ `client_request_id`. `active_event_id`는 같은 세션의 `story_events`를 참조한다. `game_time`은 마지막으로 확정한 가상 시각이다. |
| `game_days` | `session_id uuid`, `game_date date`, `status text`, `end_status text?`, `blocking_event_id uuid?`, `next_date date?` | PK `(session_id, game_date)`. `next_date`는 같은 세션의 준비된 다음 날짜를, `blocking_event_id`는 종료를 멈춘 사건을 참조한다. |
| `chat_windows` | `id uuid`, `session_id uuid`, `game_date date`, `game_starts_at timestamp`, `game_ends_at timestamp`, `opened_at timestamptz?`, `closes_at timestamptz?`, `status text` | PK `id`, FK `(session_id, game_date)` → `game_days`, UQ `(session_id, game_starts_at)`. 시작이 종료보다 앞서야 한다. 현실 시작·마감 시각은 함께 설정하며 시작이 마감보다 앞선다. 세션당 `open`은 최대 한 건이다. |
| `character_definitions` | `id uuid`, `code text`, `display_name text`, `avatar_url text?`, `profile_background_url text?`, `profile_music_title text?`, `profile_music_artist text?`, `profile_music_url text?`, `identity jsonb`, `base_routine jsonb` | PK `id`, UQ `code`. 인물 이름·공개 프로필·취향·고정 일과 같은 초기 콘텐츠를 관리한다. |
| `session_actors` | `id uuid`, `session_id uuid`, `kind text`, `definition_id uuid?`, `display_name text`, `avatar_url text?`, `profile_background_url text?`, `profile_music_title text?`, `profile_music_artist text?`, `profile_music_url text?`, `identity jsonb?`, `base_routine jsonb?` | PK `id`, FK `session_id` → `game_sessions`, FK `definition_id` → `character_definitions`. `kind`는 `player` 또는 `npc`이며, NPC에만 원형과 초기 콘텐츠가 필요하다. 세션당 플레이어 한 명, 캐릭터 원형별 NPC 한 명을 둔다. 초기 콘텐츠를 세션에 복사해 시드 변경 이후에도 저장 게임을 재현한다. |

`game_sessions.phase`는 `preparing → playing`으로 시작한다. 게임 진행에 따라 `event`, `ending_day`, `day_ready`, `ending`, `finished`를 저장한다. `game_days.status`는 `preparing`, `ready`, `playing`, `closed`다. 하루 종료를 요청하면 `end_status`가 `processing`이 되고, 대기 중인 사건이 있으면 `waiting_for_event`와 해당 사건 ID를 저장한다. 이후 `next_day_ready` 또는 `ending_ready`로 전환한다. `blocking_event_id`는 사건 대기 중에만, `next_date`는 다음 날 준비 완료 시에만 채운다.

대화 구간 상태는 `scheduled → open → closed`다. 최초 진입 시 가상 구간 길이만큼 현실 마감 시각을 정해 `opened_at`과 `closes_at`을 한 번에 기록한다. 열린 구간의 표시 시각은 가상 시작 시각과 현실 경과 시간으로 계산하며 가상 종료 시각을 넘지 않는다. 마감은 재접속과 서버 재시작 후에도 같은 값을 사용한다. 메시지 접수 가능 범위는 `opened_at <= received_at < closes_at`이다.

대화방과 공개 프로필의 캐릭터 ID는 `session_actors.id`를 사용한다. `GET /api/game/sessions/{session_id}/messenger/conversations/{conversation_id}/profile`은 해당 대화방의 NPC에서 `profile_background_url`을 `background_url`로 반환한다. 곡 제목과 아티스트를 함께 설정하면 `music` 객체로 묶고, 재생 가능한 음원이 있을 때 `profile_music_url`을 `music.audio_url`에 담는다. [메신저 화면 설계](frontend/screen_design/02_Messenger.md#대화-상대-프로필)

## 3. 메신저, 약속과 캘린더

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `conversations` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `last_read_seq bigint?` | PK `id`, UQ `(session_id, npc_actor_id)`. 플레이어와 NPC의 1:1 대화다. 읽음 위치는 같은 대화방의 항목을 참조하며 앞으로만 이동한다. |
| `conversation_items` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `seq bigint`, `kind text`, `sent_at timestamp`, `sender_actor_id uuid?`, `text text?`, `proposal_id uuid?`, `event_id uuid?`, `chat_window_id uuid?`, `received_at timestamptz?`, `reply_to_item_id uuid?`, `client_request_id uuid?`, `request_hash bytea?` | PK `id`, UQ `(session_id, conversation_id, seq)`. `kind`는 `text`, `proposal`, `event`다. 카드와 사건 링크는 같은 대화방의 원본을 참조한다. 플레이어 메시지에는 접수 시각, 대화 구간, 요청 ID와 해시를 함께 기록한다. NPC 답장의 원본은 같은 대화방의 플레이어 메시지다. |
| `date_candidates` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `starts_at timestamp`, `place text`, `activity text?`, `expires_at_game timestamp` | PK `id`. 해당 대화방에서만 제안에 사용할 수 있다. 유효 기간은 게임 시각 기준이며 기본 만료 시각은 후보 시작 시각이다. 추가 질문이나 후보 없음 응답은 후보 행을 만들지 않는다. |
| `appointment_proposals` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `candidate_id uuid?`, `starts_at timestamp`, `place text`, `activity text?`, `proposed_by text`, `status text`, `expiration_reason text?`, `decision text?`, `decided_at timestamptz?`, `client_request_id uuid?`, `request_hash bytea?` | PK `id`. `candidate_id`가 있으면 같은 대화방의 후보를 참조하고 시간·장소·활동을 제안에 복사한다. P0 제안의 시간·장소·활동은 등록 후 고정하며 응답자는 제안자의 상대방이다. |
| `appointment_reservations` | `session_id uuid`, `actor_id uuid`, `starts_at timestamp`, `proposal_id uuid` | PK `(session_id, actor_id, starts_at)`, FK `(session_id, proposal_id, starts_at)` → `appointment_proposals`. 확정 시 플레이어와 대화 상대의 예약을 각각 한 건 생성한다. 완료 후에도 예약 기록을 보존한다. |

### 저장과 조회 기준

- 텍스트 항목은 발신자와 본문을, 약속 카드는 `proposal_id`를, 사건 링크는 `event_id`를 필수로 한다. 유형별 전용 열은 다른 유형에서 비운다. 입력 메시지는 공백 제거 후 1~2,000자다. 카드 제목과 상태는 약속 및 사건 원본에서 읽는다.
- 타임라인을 추가할 때 대화방을 잠그고 `seq`를 증가시킨다. 늦게 도착한 답장의 `sent_at`은 답장을 추가할 때의 게임 시각이다. 이전 페이지는 `seq`가 커서보다 작은 항목을 가져와 각 페이지 안에서 오래된 순서로 반환한다. `last_read_message_id`는 같은 대화방의 항목에서 `seq`로 변환한다. 읽지 않은 항목은 읽음 위치 뒤의 NPC 메시지, 수신 약속 카드와 사건 링크를 기준으로 계산한다.
- 후보와 제안은 정시에 시작하고 한 시간 슬롯을 사용한다. 장소와 활동은 값이 있으면 공백 제거 후 1~200자다. 제안 상태는 `pending`, `confirmed`, `declined`, `expired`, `in_progress`, `completed`다. 만료 사유는 `expired`에서 필수이며 `start_time_passed` 또는 `schedule_conflict`를 사용한다. 결정을 받았으면 `decision`에 `accept` 또는 `decline`을 기록하고 `decided_at`을 함께 채운다.
- 미결 제안은 대화 구간이 닫혀도 시작 시각까지 유지한다. 해당 대화방에 미결 제안이 있으면 새 제안과 자유 입력을 막는다. 제안 시작 시각이 도래하면 서버가 먼저 만료를 반영해 입력 잠금을 해제한다.
- 제안 생성과 허락은 현재 게임 시각, 참여자 예약, 해당 날짜의 NPC 계획에 표시된 만남 가능 여부를 확인한다. 아직 일과가 생성되지 않은 날짜에는 NPC의 고정 일과로 가능 여부를 확인한다. 제안 등록 중 충돌은 `409 SCHEDULE_CONFLICT`다. 미결 카드의 허락을 처리하는 시점에 시작 시각 경과나 일정 충돌이 확인되면 만료 사유를 기록하고 갱신된 카드를 반환한다. 이미 기록된 동일 결정은 현재 카드 상태를 반환한다.
- 캘린더는 약속과 플레이어 예약을 조인해 선택한 날짜의 `confirmed`, `in_progress`, `completed`를 시작 시각순으로 반환한다. API 약속 ID는 제안 ID를 사용한다. 약속에 연결된 사건은 `story_events.proposal_id`로 찾는다.

## 4. 사건, 엔딩, 알림과 SNS

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `story_events` | `id uuid`, `session_id uuid`, `kind text`, `title text`, `occurs_at timestamp`, `event_order bigint`, `status text`, `presentation text`, `requires_player_interaction boolean`, `conversation_id uuid?`, `proposal_id uuid?`, `current_scene_no integer?`, `result_scene_no integer?`, `outcome_code text?` | PK `id`, UQ `(session_id, event_order)`. 약속당 사건 최대 한 건, 세션당 `ending` 사건 최대 한 건이다. 장면 번호는 해당 사건의 `event_scenes`를 참조한다. |
| `event_participants` | `session_id uuid`, `event_id uuid`, `actor_id uuid`, `attendance text` | PK `(session_id, event_id, actor_id)`. 상태는 `expected`, `attended`, `absent`다. NPC의 사건 관찰은 실제 참여 상태와 공유받은 정보에 근거해 별도로 기록한다. |
| `event_scenes` | `session_id uuid`, `event_id uuid`, `scene_no integer`, `title text`, `narration text`, `dialogue jsonb` | PK `(session_id, event_id, scene_no)`. `dialogue`는 각 원소가 `speaker_name`과 `text`를 담는 대사 배열이다. 반환한 장면을 보존한다. |
| `event_choices` | `id uuid`, `session_id uuid`, `event_id uuid`, `scene_no integer`, `display_order smallint`, `label text` | PK `id`, FK `(session_id, event_id, scene_no)` → `event_scenes`, UQ `(session_id, event_id, scene_no, display_order)`. |
| `event_decisions` | `session_id uuid`, `event_id uuid`, `scene_no integer`, `choice_id uuid`, `submitted_at timestamptz` | PK `(session_id, event_id, scene_no)`. 선택지가 같은 장면의 것인지 복합 FK로 보장한다. 장면당 확정 선택을 한 건만 저장한다. |
| `notifications` | `id uuid`, `session_id uuid`, `occurred_at timestamp`, `summary text`, `conversation_id uuid?`, `event_id uuid?`, `read_at timestamptz?`, `dedupe_key text` | PK `id`, UQ `(session_id, dedupe_key)`. 대화방·사건 중 하나를 참조한다. 사건이 메신저에서 진행되면 해당 대화방은 사건에서 조회한다. |
| `sns_posts` | `id uuid`, `session_id uuid`, `author_actor_id uuid`, `published_at timestamp`, `text text`, `image_url text?`, `category text`, `proposal_id uuid?` | PK `id`. 작성자는 세션의 NPC다. 분류는 `daily` 또는 `date`이며, 데이트 게시물은 관련 확정 약속을 참조한다. 승인된 공개 문구와 이미지 경로를 저장한다. |

`story_events.kind`는 `appointment`, `story`, `ending`이다. 일반 사건은 `scheduled`, `awaiting_choice`, `resolved`, `completed`를 사용한다. 사건은 `(occurs_at, event_order)` 순서로 처리한다. `presentation`은 `messenger` 또는 `scene`이며, 메신저 사건은 대화방이 필요하다. 플레이어의 참여가 필요한 사건에서는 게임 시각을 멈춘다. 이미 적용한 선택을 다시 받으면 결과를 조회하고, 같은 장면에 다른 선택을 보내면 `CHOICE_ALREADY_SUBMITTED`를 반환한다. `resolved` 사건에서 계속하기를 처리하면 같은 트랜잭션에서 사건 완료와 세션 재개를 기록한다.

최종 에피소드는 `kind=ending`인 사건으로 저장하고 엔딩 API에서 조회한다. 마지막 날 종료 후 열리고, 선택이 필요한 경우 `awaiting_choice`, 결말 표시 시 `resolved`, 이야기 마치기 성공 시 `completed`를 반환한다. `game_sessions.phase=finished`는 최종 사건 완료와 함께 기록한다. 실제 만남·불발 결과는 `story_events.outcome_code`를 기준으로 이후 서사에 전달한다.

알림 목록 조회는 읽음 시각을 바꾸지 않는다. 홈의 미확인 알림 수는 `read_at IS NULL`인 행을 센다. SNS 피드는 공개 게시물만 읽으며 NPC의 비공개 일정과 기억은 피드 조회에 포함하지 않는다.

## 5. NPC 내부 상태와 비동기 처리

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `npc_states` | `session_id uuid`, `npc_actor_id uuid`, `emotion jsonb`, `version bigint`, `last_reflected_seq bigint` | PK `(session_id, npc_actor_id)`. 상태 버전은 1, 관찰 처리 위치는 0에서 시작한다. |
| `npc_relationships` | `session_id uuid`, `npc_actor_id uuid`, `target_actor_id uuid`, `trust text`, `closeness text`, `intent text`, `unresolved_issues jsonb`, `basis_memory_seq bigint?` | PK `(session_id, npc_actor_id, target_actor_id)`. 같은 세션의 서로 다른 인물이며, 방향별로 별도의 관계 인식을 기록한다. 근거가 있으면 소유 NPC의 기억을 참조한다. |
| `npc_goals` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `kind text`, `target_actor_id uuid?`, `description text`, `status text`, `basis_memory_seq bigint?` | PK `id`. `kind`는 `personal`, `relationship`이다. 관계 목표는 대상이 필요하다. 상태는 `active`, `on_hold`, `completed`, `abandoned`다. |
| `npc_memories` | `session_id uuid`, `npc_actor_id uuid`, `seq bigint`, `kind text`, `statement_kind text`, `content text`, `importance smallint`, `observed_at timestamp`, `source_item_id uuid?`, `source_event_id uuid?`, `source_proposal_id uuid?`, `dedupe_key text` | PK `(session_id, npc_actor_id, seq)`, UQ `(session_id, npc_actor_id, dedupe_key)`. 유형은 `observation`, `reflection`, `plan`이다. `statement_kind`는 사실, 전달받은 주장, 해석, 의도에 각각 `fact`, `reported_claim`, `interpretation`, `intention`을 사용한다. 중요도는 0 이상이다. 참조가 있는 콘텐츠는 소유 NPC가 실제로 알 수 있는 범위에서 기록한다. |
| `npc_memory_sources` | `session_id uuid`, `npc_actor_id uuid`, `memory_seq bigint`, `source_seq bigint` | 네 열이 PK다. 두 순번 모두 같은 NPC의 기억을 참조한다. 근거 순번은 결과 순번보다 작다. 성찰이나 계획의 근거가 여러 건일 때 한 건씩 연결한다. |
| `npc_daily_scenarios` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `game_date date`, `scenario jsonb`, `created_at timestamptz` | PK `id`, UQ `(session_id, npc_actor_id, game_date)`. 감독이 인물에게 전달한 당일 시나리오를 저장한다. |
| `npc_day_plans` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `game_date date`, `scenario_id uuid?`, `version integer`, `basis_state_version bigint`, `effective_from_game timestamp`, `is_current boolean`, `created_at timestamptz` | PK `id`, UQ `(session_id, npc_actor_id, game_date, version)`. 날짜별 현재 계획은 NPC당 최대 한 건이다. 시나리오가 있으면 같은 NPC·날짜의 행을 참조한다. 적용 시작 시각을 기록해 중간에 일과가 바뀐 슬롯의 이전 계획을 재현한다. |
| `npc_plan_slots` | `session_id uuid`, `plan_id uuid`, `hour smallint`, `activity text`, `contact_mode text`, `can_meet boolean`, `intent jsonb?` | PK `(session_id, plan_id, hour)`, `hour`는 0~23이다. `contact_mode`는 `normal`, `brief`, `defer`다. 하루 계획을 활성화할 때 24개 슬롯과 확정 약속의 반영 여부를 검증한다. |
| `game_jobs` | `id uuid`, `session_id uuid`, `kind text`, `dedupe_key text`, `payload jsonb`, `status text`, `attempt_count integer`, `run_after timestamptz?`, `lease_until timestamptz?`, `lease_token uuid?`, `last_error_code text?`, `created_at timestamptz` | PK `id`, UQ `(session_id, kind, dedupe_key)`. 초기 상태는 `queued`이며 `run_after`가 필요하다. 실행 중인 `running`에는 만료 시각과 임대 토큰이 필요하다. 다음 게임 구간 대기, 완료, 실패는 각각 `waiting`, `succeeded`, `failed`다. |

NPC 소유 상태·관계·목표·기억은 `(session_id, npc_actor_id)`로 조회한다. 메시지 수신 시 전달 기록과 메시지 속 주장을 구분한다. `source_item_id`로 원문을 추적할 수 있게 하고, 직접 참여한 사건과 다른 인물에게 들은 이야기는 관찰 유형을 구분해 저장한다. 감독에게는 공개 가능한 사건·행동 요약을, 데이트 도우미에게는 만남 가능 여부와 공유된 선호를 전달한다.

날짜와 NPC별로 감독 시나리오를 확정한 뒤 해당 NPC의 목표와 일과를 만든다. 성공한 재계획은 이전 계획의 지나간 시간과 확정 약속을 보존하고 현재 슬롯의 남은 구간과 미래 일과를 바꾼다. 새 계획의 슬롯 24개를 검증한 다음 한 트랜잭션에서 현재 버전을 교체한다. 생성에 실패하면 해당 날짜의 유효 계획을 유지하거나 고정 일과와 확정 약속을 반영한 기본 계획을 활성화한다.

관찰의 중요도가 성찰 조건을 충족하면 처리할 범위를 먼저 정한다. 결과를 반영할 때 상태 버전과 관찰 처리 위치가 시작 때와 같은지 확인하고, 감정·관계·목표와 처리 위치를 같은 트랜잭션에서 갱신한다. 실패 시 처리 위치를 유지하며 이미 지나간 순번까지 다시 반영하지 않는다. 메모리 본문과 출처가 P0 저장 기준이며, 임베딩 컬럼·모델·차원·검색 인덱스는 임베딩 모델 선정 후 별도 마이그레이션으로 정의한다.

## 6. 주요 테이블 관계

```mermaid
erDiagram
    GAME_SESSIONS ||--|{ GAME_DAYS : "날짜별 진행"
    GAME_DAYS ||--o{ CHAT_WINDOWS : "대화 구간"
    GAME_SESSIONS ||--|{ SESSION_ACTORS : "플레이어와 NPC"
    CHARACTER_DEFINITIONS o|--o{ SESSION_ACTORS : "NPC 초기값"
    SESSION_ACTORS ||--o| CONVERSATIONS : "NPC별 대화방"
    CONVERSATIONS ||--o{ CONVERSATION_ITEMS : "타임라인"
    CONVERSATIONS ||--o{ DATE_CANDIDATES : "데이트 후보"
    CONVERSATIONS ||--o{ APPOINTMENT_PROPOSALS : "약속 제안"
    DATE_CANDIDATES o|--o{ APPOINTMENT_PROPOSALS : "후보 사용"
    APPOINTMENT_PROPOSALS ||--o{ APPOINTMENT_RESERVATIONS : "참여자 시간 예약"
    SESSION_ACTORS ||--o{ APPOINTMENT_RESERVATIONS : "배정된 시간"
    APPOINTMENT_PROPOSALS o|--o| STORY_EVENTS : "약속 사건"
    GAME_SESSIONS ||--o{ STORY_EVENTS : "사건과 엔딩"
    STORY_EVENTS ||--o{ EVENT_PARTICIPANTS : "실제 참여"
    STORY_EVENTS ||--o{ EVENT_SCENES : "장면"
    EVENT_SCENES ||--o{ EVENT_CHOICES : "선택지"
    EVENT_CHOICES ||--o| EVENT_DECISIONS : "선택 확정"
    GAME_SESSIONS ||--o{ NOTIFICATIONS : "알림"
    SESSION_ACTORS ||--o{ SNS_POSTS : "공개 게시물"
```

```mermaid
erDiagram
    SESSION_ACTORS ||--o| NPC_STATES : "NPC 상태"
    NPC_STATES ||--o{ NPC_RELATIONSHIPS : "관계 인식"
    NPC_STATES ||--o{ NPC_GOALS : "목표"
    NPC_STATES ||--o{ NPC_MEMORIES : "개별 기억"
    NPC_MEMORIES ||--o{ NPC_MEMORY_SOURCES : "근거 연결"
    GAME_DAYS ||--o{ NPC_DAILY_SCENARIOS : "NPC별 서사"
    GAME_DAYS ||--o{ NPC_DAY_PLANS : "NPC별 계획 버전"
    NPC_DAILY_SCENARIOS o|--o{ NPC_DAY_PLANS : "계획 입력"
    NPC_DAY_PLANS ||--|{ NPC_PLAN_SLOTS : "시간 단위 일과"
    GAME_SESSIONS ||--o{ GAME_JOBS : "재시도할 작업"
```

## 7. 인덱스와 트랜잭션 경계

같은 세션을 넘어 대화방·장면·NPC 소속까지 확인해야 하는 참조는 아래 복합 FK로 둔다.

| 출발 열 | 참조 대상 열 |
|---|---|
| `conversations(session_id, id, last_read_seq)` | `conversation_items(session_id, conversation_id, seq)` |
| `conversation_items(session_id, conversation_id, reply_to_item_id)` | `conversation_items(session_id, conversation_id, id)` |
| `conversation_items(session_id, conversation_id, proposal_id)` | `appointment_proposals(session_id, conversation_id, id)` |
| `conversation_items(session_id, conversation_id, event_id)` | `story_events(session_id, conversation_id, id)` |
| `appointment_proposals(session_id, conversation_id, candidate_id)` | `date_candidates(session_id, conversation_id, id)` |
| `story_events(session_id, id, current_scene_no)`, 결과 장면도 동일 | `event_scenes(session_id, event_id, scene_no)` |
| `event_decisions(session_id, event_id, scene_no, choice_id)` | `event_choices(session_id, event_id, scene_no, id)` |
| `npc_day_plans(session_id, npc_actor_id, game_date, scenario_id)` | `npc_daily_scenarios(session_id, npc_actor_id, game_date, id)` |

| 대상 | 인덱스 또는 제약 | 사용 흐름 |
|---|---|---|
| `session_actors` | 부분 유일 `(session_id) WHERE kind = 'player'`, UQ `(session_id, definition_id)` | 세션당 하나의 플레이어와 캐릭터별 NPC 중복 방지 |
| `chat_windows` | 부분 유일 `(session_id) WHERE status = 'open'`, `(session_id, opened_at DESC)` | 대화 구간 개방 및 마감 시점 조회 |
| `conversation_items` | UQ `(session_id, conversation_id, seq)`, 부분 유일 `(session_id, client_request_id) WHERE client_request_id IS NOT NULL`, `(session_id, conversation_id, sent_at DESC, seq DESC)` | 내역, 읽음, 재시도, 최근 활동 |
| `appointment_proposals` | 부분 유일 `(session_id, conversation_id) WHERE status = 'pending'`, 부분 유일 `(session_id, client_request_id) WHERE client_request_id IS NOT NULL`, `(session_id, starts_at, id)` | 미결 카드, 재시도, 일자별 약속 |
| `appointment_reservations` | PK `(session_id, actor_id, starts_at)`, `(session_id, proposal_id)` | 참여자의 시간 충돌 검사 및 카드 조회 |
| `story_events` | `(session_id, status, occurs_at, event_order)`, 부분 유일 `(session_id) WHERE kind = 'ending'`, UQ `(session_id, proposal_id)` | 도래 사건, 최종 에피소드, 약속별 사건 |
| `notifications`, `sns_posts` | 각각 `(session_id, occurred_at DESC, id DESC)`, `(session_id, published_at DESC, id DESC)`, 알림에 부분 인덱스 `(session_id) WHERE read_at IS NULL` | 최신순 커서와 미확인 알림 수 |
| `npc_day_plans` | 부분 유일 `(session_id, npc_actor_id, game_date) WHERE is_current` | 현재 NPC 일과 버전 |
| `game_jobs` | 부분 인덱스 `(run_after, id) WHERE status = 'queued'`, 부분 인덱스 `(lease_until, id) WHERE status = 'running'` | 실행할 작업 선택과 재시작 이후 작업 회수 |

표는 기본 조회 경로를 나타낸다. 부분 유일 인덱스는 열린 구간·미결 카드처럼 현재 상태에만 적용되는 개수 제한에 사용한다. 목록 커서는 목록 종류와 세션 범위를 검증하고, 알림과 SNS는 게임 시각이 같을 때 ID로 순서를 고정한다. [PostgreSQL 부분 인덱스](https://www.postgresql.org/docs/17/indexes-partial.html)

| 흐름 | 원자적으로 반영할 상태 |
|---|---|
| 세션 생성 | `client_request_id`를 기준으로 세션을 한 건 생성한다. 첫 날짜, 플레이어·NPC, 대화방, 첫날 준비 작업을 함께 등록한다. 중복 키가 생기면 먼저 생성된 세션을 읽는다. |
| 메시지·제안 등록 | 먼저 같은 요청 ID의 성공 기록을 찾는다. 요청 해시는 동작, 경로의 대화방 ID, 정규화된 본문으로 비교하고 동일하면 생성한 메시지나 카드를 반환한다. 해시가 다르면 `409 REQUEST_ID_REUSED`다. 새 요청은 입력 조건을 검증한 뒤 타임라인 항목과 필요한 답장·판단 작업을 함께 저장한다. |
| 대화 시간과 답장 | 신규 플레이어 메시지 접수는 서버에서 기록한 실제 접수 시각으로 마감을 확인한다. 이미 접수한 메시지의 답장 작업은 마감 후에도 결과를 추가할 수 있다. 같은 메시지의 답장은 원본 메시지 ID, 구간당 NPC 선제 연락은 구간 ID와 NPC ID로 작업 중복을 막는다. 연락 불가로 보류한 작업은 이후 대화 구간에서 다시 판단한다. |
| 약속 허락 | 참여자 최신 일정과 미결 상태를 확인하고 두 예약, 카드 상태, 예정 사건을 함께 반영한다. 어느 한 예약에서 유일 제약 충돌이 나면 예약 삽입 전 세이브포인트로 돌아가 두 예약을 모두 취소하고 `expired`와 사유를 기록한다. 결정이 이미 저장되어 있으면 같은 결정은 현재 카드를 반환하고 다른 결정은 `PROPOSAL_RESOLVED`를 반환한다. |
| 하루 종료·사건 선택 | 날짜 행의 종료 상태로 중복 실행을 막는다. 도래 사건을 순서대로 처리하고 선택이 필요하면 해당 상태를 기록한다. 선택 결과와 다음 장면, 또는 완료와 세션 재개를 함께 저장한다. 준비 작업과 결과는 날짜별로 이어서 처리한다. |
| 작업 실행과 복구 | 외부 에이전트를 부르기 전에 작업을 짧은 트랜잭션으로 확보한다. 반환 결과를 적용하기 전 작업 임대 토큰과 대상 상태를 다시 확인하고 상태 변경과 작업 완료를 함께 커밋한다. 만료된 실행 임대는 회수하며, 이미 반영된 결과는 재적용하지 않는다. |

세션 내 상태를 변경하는 P0 경로는 `game_sessions` 행부터 잠근 뒤 날짜·대화방·약속·NPC 행을 갱신한다. 외부 에이전트 호출은 잠금을 푼 뒤 실행하고 저장 직전에 버전과 선행 상태를 재검증한다. 본인 소유 NPC 여부, 정확히 24개 슬롯, 예약 참여자 두 명 등의 여러 행 조건은 같은 트랜잭션 안에서 확인한다. [PostgreSQL 행 잠금](https://www.postgresql.org/docs/17/explicit-locking.html#LOCKING-ROWS)

## 8. 마이그레이션 적용 순서

1. `game_sessions`, `game_days`, 캐릭터 초기 콘텐츠, `session_actors`, `chat_windows`를 만든다.
2. 대화방, 후보, 약속·예약, 사건·장면·선택지, 타임라인을 만든다. 세션의 활성 사건, 날짜 진행의 대기 사건, 대화방의 읽음 위치, 사건의 현재·결과 장면처럼 서로 참조하는 FK는 양쪽 테이블을 만든 뒤 추가한다.
3. 알림, SNS, NPC 내부 상태와 작업 테이블을 만든다. 부분 인덱스와 조회 인덱스를 추가하고 초기 캐릭터 데이터를 등록한다.
4. 첫 번째 확인 시나리오에서 새 세션 생성, 대화 구간 시작, 메시지 접수, 서버 재시작 후 대화 마감·내역 복원을 검증한다. 이어서 중복 전송, 같은 시각 약속 동시 허락, 사건 선택 재전송, 같은 NPC의 중복 성찰, 다른 세션 ID에 대한 참조 차단을 검증한다.
