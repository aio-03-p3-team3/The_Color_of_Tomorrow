---
status: ACTIVE
---

# PostgreSQL 데이터베이스 스키마 설계

| 항목 | 내용 |
|---|---|
| 상태 | P0 PostgreSQL 마이그레이션 및 API 적용 |
| 저장소 | PostgreSQL 17, `game`·`integration` 스키마 |
| 범위 | 게임 세션, 시간, 메신저, 약속, 캘린더, SNS, 홈 알림, 사건·엔딩, NPC 상태, 외부 연동 |
| 현재 적용 범위 | Compose 초기화에서 `vector`와 두 스키마를 준비한다. Alembic `0001`부터 `0006`까지 게임 테이블, 작업 큐와 NPC 기억 임베딩 테이블을 적용한다. |

[게임 시스템 기획서](01_Game_System_Design.md) · [동적 시나리오 시스템](01-1_Scenario_System_Design.md) · [캐릭터 상태 설계](04_Character_State_Design.md) · [API 계약과 Swagger](DEVELOPMENT.md#api-계약과-swagger)

## 1. 공통 규칙

| 스키마 | 소유 데이터 |
|---|---|
| `game` | 인물·장소 콘텐츠와 플레이 결과를 저장한다. 가상 스마트폰의 대화, 약속, SNS, 홈 알림과 NPC의 기억·성찰·일과가 포함된다. 외부 에이전트가 만든 결과도 검증을 거쳐 게임에 확정되면 여기 저장한다. |
| `integration` | 외부 에이전트의 작업 등록·재시도·실행 임대·오류 코드를 관리한다. Alembic 이력도 이 스키마에 둔다. 작업의 `session_id`는 `game.game_sessions`를 참조하며, `game`의 테이블은 `integration`의 행을 참조하지 않는다. |
| `public` | `vector` 확장을 설치한다. |

- 마이그레이션과 ORM 모델에는 스키마를 명시한다. 초기화된 빈 DB에서는 앱 계정이 `game`과 `integration`을 소유하며, 두 스키마를 같은 PostgreSQL 트랜잭션에서 갱신할 수 있다. [로컬 DB 초기화](DEVELOPMENT.md#api-계약과-swagger)
- API에 노출하는 ID는 `uuid`다. 각 테이블의 `id`는 서버에서 생성한다. 표에서 `?`가 붙은 열만 NULL을 허용한다. `PK`, `FK`, `UQ`는 기본 키, 외래 키, 유일 제약을 뜻한다.
- 게임 날짜에는 `date`, 게임 시각에는 시간대 없는 `timestamp`, 현실 기준 접수·마감·작업 실행에는 `timestamptz`를 사용한다. API는 가상 시각을 오프셋 없이, 실제 시각을 UTC 오프셋과 함께 반환한다. [PostgreSQL 날짜·시간 타입](https://www.postgresql.org/docs/17/datatype-datetime.html)
- 모든 플레이 데이터는 `session_id`를 포함한다. 다른 세션 소속 행을 참조하지 못하도록 외래 키를 `(session_id, id)` 또는 대화방·NPC까지 포함하는 복합 키로 구성한다. 참조 대상에 대응하는 `UQ`를 둔다. 입력 경로의 세션과 리소스도 함께 조회한다. [PostgreSQL 제약 조건](https://www.postgresql.org/docs/17/ddl-constraints.html)
- 고정 키와 JWT 서명 키는 서버 환경변수에 두고, 토큰은 서버가 서명과 만료를 검증한다. 외부 에이전트의 서비스 키도 서버 환경변수에서 읽는다. 게임 세션 UUID는 저장 게임을 식별하며, 같은 고정 키에서 발급받은 토큰은 같은 플레이어 범위에서 유효하다.
- 상태는 계약의 문자열 값으로 저장하고 허용 값은 `CHECK`로 제한한다. `jsonb`는 콘텐츠, 장면, 에이전트 입출력처럼 내부 구조가 바뀔 수 있는 데이터에 사용한다. 조회·참조·충돌 검사에 필요한 값은 별도 열로 둔다.

## 2. 게임 세션과 시간

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `game.game_sessions` | `id uuid`, `client_request_id uuid`, `current_game_date date`, `game_time timestamp`, `phase text`, `active_event_id uuid?`, `created_at timestamptz` | PK `id`, UQ `client_request_id`. `(id, current_game_date)`는 `game.game_days(session_id, game_date)`를 참조한다. 세션과 첫 날짜를 같은 트랜잭션에서 추가할 수 있도록 이 FK는 `DEFERRABLE INITIALLY DEFERRED`로 둔다. 활성 사건도 같은 세션에 속한다. `game_time`은 마지막으로 확정한 가상 시각이다. |
| `game.game_days` | `session_id uuid`, `game_date date`, `status text`, `end_status text?`, `blocking_event_id uuid?`, `next_date date?` | PK `(session_id, game_date)`. `next_date`는 같은 세션의 준비된 다음 날짜를, `blocking_event_id`는 종료를 멈춘 사건을 참조한다. |
| `game.chat_windows` | `id uuid`, `session_id uuid`, `game_date date`, `start_hour smallint`, `opened_at timestamptz?`, `closes_at timestamptz?`, `status text` | PK `id`, FK `(session_id, game_date)` → `game.game_days`, UQ `(session_id, game_date, start_hour)`, CHECK `start_hour BETWEEN 0 AND 23`. 현실 시작·마감 시각은 함께 기록한다. 세션당 `open`은 최대 한 건이다. |
| `game.character_definitions` | `id uuid`, `code text`, `display_name text`, `avatar_url text?`, `profile_background_url text?`, `profile_music_title text?`, `profile_music_artist text?`, `profile_music_url text?`, `public_preferences text[]`, `identity jsonb`, `base_routine jsonb` | PK `id`, UQ `code`. 인물 이름·공개 프로필·공개 취향·고정 일과 같은 초기 콘텐츠를 관리한다. 공개 취향의 기본값은 빈 배열이다. |
| `game.session_actors` | `id uuid`, `session_id uuid`, `kind text`, `definition_id uuid?`, `display_name text`, `avatar_url text?`, `profile_background_url text?`, `profile_music_title text?`, `profile_music_artist text?`, `profile_music_url text?`, `public_preferences text[]`, `identity jsonb?`, `base_routine jsonb?` | PK `id`, FK `session_id` → `game.game_sessions`, FK `definition_id` → `game.character_definitions`. `kind`는 `player` 또는 `npc`이며, NPC에만 원형과 초기 콘텐츠가 필요하다. 세션당 플레이어 한 명, 캐릭터 원형별 NPC 한 명을 둔다. 초기 콘텐츠를 세션에 복사하고, NPC가 플레이어에게 공유한 취향을 `public_preferences`에 추가할 수 있다. |
| `game.date_venues` | `id uuid`, `code text`, `name text`, `activities text[]`, `is_active boolean` | PK `id`, UQ `code`. 데이트 도우미가 제안할 게임 속 장소와 그곳에서 가능한 활동 목록을 제공한다. 후보와 카드에는 확정된 당시 표시 이름과 활동을 복사한다. |

`game_sessions.phase`는 `preparing → playing`으로 시작한다. 게임 진행에 따라 `event`, `ending_day`, `day_ready`, `ending`, `finished`를 저장한다. `game_days.status`는 `preparing`, `ready`, `playing`, `closed`다. 하루 종료를 요청하면 `end_status`가 `processing`이 되고, 대기 중인 사건이 있으면 `waiting_for_event`와 해당 사건 ID를 저장한다. 이후 `next_day_ready` 또는 `ending_ready`로 전환한다. `blocking_event_id`는 사건 대기 중에만, `next_date`는 다음 날 준비 완료 시에만 채운다.

세션 응답의 `game_date`는 `game_sessions.current_game_date`에서 읽고, 다음 날 시작을 확정할 때 변경한다. `server_now`는 응답을 만드는 시점의 실제 서버 시각이다. 홈은 열린 구간의 `closes_at`과 `server_now`의 차이로 남은 시간을 계산하고 0에 도달하면 세션 상태를 다시 조회한다. 취침 요청과 재조회에는 API 응답의 `game_date`를 사용한다.

API의 `game_starts_at`은 `game_date`의 00:00에 `start_hour`만큼 시간을 더한 값이다. `game_ends_at`은 시작 시각에 한 시간을 더해 계산한다. `start_hour=23`이면 종료 경계는 다음 날 00:00이며, 구간의 `game_date`는 시작 날짜다. 다음 날 플레이는 취침과 다음 날 시작 절차를 따른다.

대화 구간 상태는 `scheduled → open → closed`다. `scheduled`의 실제 시작·마감은 NULL이다. 최초 진입 시 `opened_at`과 실제 60분 뒤의 `closes_at`을 한 번에 기록하고 `open`으로 전환한다. `open`과 `closed`는 두 시각을 필수로 한다. 플레이 중에는 시작 시각에 실제 경과 시간을 더해 게임 진행 목표 시각을 계산하며, 먼저 도래한 선택 사건이 있으면 그 시각에 멈춘다. 재접속과 서버 재시작 시 기록된 마감 시각을 사용한다. 신규 메시지를 받으려면 세션이 `playing`이고 접수 시각이 `opened_at <= received_at < closes_at`에 속해야 한다.

대화방과 공개 프로필의 캐릭터 ID는 `session_actors.id`를 사용한다. `GET /api/game/sessions/{session_id}/messenger/conversations/{conversation_id}/profile`은 해당 대화방의 NPC에서 `profile_background_url`을 `background_url`로 반환한다. 곡 제목과 아티스트를 함께 설정하면 `music` 객체로 묶고, 재생 가능한 음원이 있을 때 `profile_music_url`을 `music.audio_url`에 담는다. [메신저 화면 설계](frontend/screen_design/02_Messenger.md#대화-상대-프로필)

캐릭터 원형과 세션 인물에서 곡 제목과 아티스트는 함께 채우고, 음원 URL은 두 값이 있을 때 사용할 수 있다. 기본 배경, 음악 재생·정지, 뒤로 갈 때의 스크롤 복원은 화면 상태로 관리한다.

## 3. 메신저, 약속과 캘린더

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `game.conversations` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `last_read_seq bigint?` | PK `id`, UQ `(session_id, npc_actor_id)`. 플레이어와 NPC의 1:1 대화다. 읽음 위치는 같은 대화방의 항목을 참조하며 앞으로만 이동한다. |
| `game.conversation_items` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `seq bigint`, `kind text`, `sent_at timestamp`, `sender_actor_id uuid?`, `text text?`, `proposal_id uuid?`, `event_id uuid?`, `chat_window_id uuid?`, `received_at timestamptz?`, `reply_to_item_id uuid?`, `client_request_id uuid?`, `request_hash bytea?` | PK `id`, UQ `(session_id, conversation_id, seq)`. `kind`는 `text`, `proposal`, `event`다. 카드와 사건 링크는 같은 대화방의 원본을 참조한다. 플레이어 메시지에는 접수 시각, 대화 구간, 요청 ID와 해시를 함께 기록한다. NPC 답장의 원본은 같은 대화방의 플레이어 메시지다. |
| `game.date_candidates` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `starts_at timestamp`, `place text`, `activity text?`, `expires_at_game timestamp` | PK `id`. 해당 대화방에서만 제안에 사용할 수 있다. 유효 기간은 게임 시각 기준이며 기본 만료 시각은 후보 시작 시각이다. 추가 질문이나 후보 없음 응답은 후보 행을 만들지 않는다. |
| `game.appointment_proposals` | `id uuid`, `session_id uuid`, `conversation_id uuid`, `candidate_id uuid?`, `starts_at timestamp`, `place text`, `activity text?`, `proposed_by text`, `status text`, `expiration_reason text?`, `decision text?`, `decided_at timestamptz?`, `client_request_id uuid?`, `request_hash bytea?` | PK `id`. `candidate_id`가 있으면 같은 대화방의 후보를 참조하고 시간·장소·활동을 제안에 복사한다. P0 제안의 시간·장소·활동은 등록 후 고정하며 응답자는 제안자의 상대방이다. |
| `game.appointment_reservations` | `session_id uuid`, `actor_id uuid`, `starts_at timestamp`, `proposal_id uuid` | PK `(session_id, actor_id, starts_at)`, FK `(session_id, proposal_id, starts_at)` → `game.appointment_proposals`. 확정 시 플레이어와 대화 상대의 예약을 각각 한 건 생성한다. 완료 후에도 예약 기록을 보존한다. |

### 저장과 조회 기준

- 텍스트 항목은 발신자와 본문을, 약속 카드는 `proposal_id`를, 사건 링크는 `event_id`를 필수로 한다. 유형별 전용 열은 다른 유형에서 비운다. 입력 메시지는 공백 제거 후 1~2,000자다. 카드 제목과 상태는 약속 및 사건 원본에서 읽는다.
- 타임라인을 추가할 때 대화방을 잠그고 `seq`를 증가시킨다. 늦게 도착한 답장의 `sent_at`은 답장을 추가할 때의 게임 시각이다. 이전 페이지는 `seq`가 커서보다 작은 항목을 가져와 각 페이지 안에서 오래된 순서로 반환한다. `last_read_message_id`는 같은 대화방의 항목에서 `seq`로 변환한다. 읽지 않은 항목은 읽음 위치 뒤의 NPC 메시지, 수신 약속 카드와 사건 링크를 기준으로 계산한다.
- 도우미는 선택한 인물의 `public_preferences`, 활성 `date_venues`, 서버가 확정 약속과 현재 일과에서 계산한 가능한 시간만 받는다. 추가 질문에 대한 답과 기존 입력은 화면에서 합쳐 다시 요청한다. 후보의 대화방과 정시 시작·만료를 확인한 뒤 저장하며, 메신저 카드로 전달할 때 최신 일정으로 다시 검증한다.
- 후보와 제안은 정시에 시작하고 한 시간 슬롯을 사용한다. 장소와 활동은 값이 있으면 공백 제거 후 1~200자다. 제안 상태는 `pending`, `confirmed`, `declined`, `expired`, `in_progress`, `completed`다. 만료 사유는 `expired`에서 필수이며 `start_time_passed` 또는 `schedule_conflict`를 사용한다. 결정을 받았으면 `decision`에 `accept` 또는 `decline`을 기록하고 `decided_at`을 함께 채운다.
- 미결 제안은 대화 구간이 닫혀도 시작 시각까지 유지한다. 해당 대화방에 미결 제안이 있으면 새 제안과 자유 입력을 막는다. 제안 시작 시각이 도래하면 서버가 먼저 만료를 반영해 입력 잠금을 해제한다.
- 제안 생성과 허락은 현재 게임 시각, 참여자 예약, 해당 날짜의 NPC 계획에 표시된 만남 가능 여부를 확인한다. 아직 일과가 생성되지 않은 날짜에는 NPC의 고정 일과로 가능 여부를 확인한다. 제안 등록 중 충돌은 `409 SCHEDULE_CONFLICT`다. 미결 카드의 허락을 처리하는 시점에 시작 시각 경과나 일정 충돌이 확인되면 만료 사유를 기록하고 갱신된 카드를 반환한다. 이미 기록된 동일 결정은 현재 카드 상태를 반환한다.
- 캘린더는 약속과 플레이어 예약을 조인해 선택한 날짜의 `confirmed`, `in_progress`, `completed`를 시작 시각순으로 반환한다. API 약속 ID는 제안 ID를 사용한다. 약속에 연결된 사건은 `story_events.proposal_id`로 찾는다.

## 4. 사건, 엔딩, 알림과 SNS

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `game.story_events` | `id uuid`, `session_id uuid`, `kind text`, `title text`, `occurs_at timestamp`, `place text?`, `event_order bigint`, `status text`, `presentation text`, `requires_player_interaction boolean`, `conversation_id uuid?`, `proposal_id uuid?`, `current_scene_no integer?`, `result_scene_no integer?`, `outcome_code text?` | PK `id`, UQ `(session_id, event_order)`. 약속당 사건 최대 한 건, 세션당 `ending` 사건 최대 한 건이다. 약속 사건에 필요한 장소는 해당 카드에서 읽으며, 그 외 사건의 장소는 정해졌을 때 저장한다. 장면 번호는 같은 사건의 장면을 참조한다. |
| `game.event_participants` | `session_id uuid`, `event_id uuid`, `actor_id uuid`, `attendance text` | PK `(session_id, event_id, actor_id)`. 상태는 `expected`, `attended`, `absent`다. NPC의 사건 관찰은 실제 참여 상태와 공유받은 정보에 근거해 별도로 기록한다. |
| `game.event_scenes` | `session_id uuid`, `event_id uuid`, `scene_no integer`, `title text`, `narration text`, `dialogue jsonb` | PK `(session_id, event_id, scene_no)`. `dialogue`는 각 원소가 `speaker_name`과 `text`를 담는 대사 배열이다. 반환한 장면을 보존한다. |
| `game.event_choices` | `id uuid`, `session_id uuid`, `event_id uuid`, `scene_no integer`, `display_order smallint`, `label text` | PK `id`, FK `(session_id, event_id, scene_no)` → `game.event_scenes`, UQ `(session_id, event_id, scene_no, display_order)`. |
| `game.event_decisions` | `session_id uuid`, `event_id uuid`, `scene_no integer`, `choice_id uuid`, `submitted_at timestamptz` | PK `(session_id, event_id, scene_no)`. 선택지가 같은 장면의 것인지 복합 FK로 보장한다. 장면당 확정 선택을 한 건만 저장한다. |
| `game.notifications` | `id uuid`, `session_id uuid`, `occurred_at timestamp`, `summary text`, `conversation_id uuid?`, `event_id uuid?`, `read_at timestamptz?`, `dedupe_key text` | PK `id`, UQ `(session_id, dedupe_key)`. 홈에 표시하며 대화방·사건 중 하나를 참조한다. 사건이 메신저에서 진행되면 해당 대화방은 사건에서 조회한다. |
| `game.sns_posts` | `id uuid`, `session_id uuid`, `author_actor_id uuid`, `published_at timestamp`, `text text`, `image_url text?`, `category text`, `proposal_id uuid?`, `source_memory_seq bigint?` | PK `id`. 작성자는 세션의 NPC다. 분류는 `daily` 또는 `date`이며, 데이트 게시물에는 관련 확정 약속과 작성자가 경험한 관찰 한 건이 필요하다. 승인된 공개 문구와 이미지 경로를 저장한다. |

`story_events.kind`는 `appointment`, `story`, `ending`이다. 일반 사건은 `scheduled`, `awaiting_choice`, `resolved`, `completed`를 사용한다. 사건은 `(occurs_at, event_order)` 순서로 처리한다. `presentation`은 `messenger` 또는 `scene`이며, 메신저 사건은 대화방이 필요하다. 플레이어의 참여가 필요한 사건에서는 게임 시각을 멈춘다. 약속 사건이 시작되면 카드를 `in_progress`로 갱신한다. 이미 적용한 선택을 다시 받으면 결과를 조회하고, 같은 장면에 다른 선택을 보내면 `CHOICE_ALREADY_SUBMITTED`를 반환한다. 결과가 확정되면 실제 참석 여부와 `outcome_code`, 결과 장면을 함께 저장한다. `resolved` 사건에서 계속하기를 처리하면 사건과 관련 약속을 `completed`로 바꾸고 세션 재개를 기록한다. 플레이어 행동 없이 끝나는 사건은 결과를 확정할 때 완료도 함께 처리한다. `resolved`와 `completed` 조회는 저장된 결과와 빈 선택지 배열을 반환한다.

최종 에피소드는 `kind=ending`인 사건으로 저장하고 엔딩 API에서 조회한다. 마지막 날 종료 후 열리고, 선택이 필요한 경우 `awaiting_choice`, 결말 표시 시 `resolved`, 이야기 마치기 성공 시 `completed`를 반환한다. 최종 선택이 없는 에피소드도 결과 장면을 현재 표시 장면으로 제공한다. `game_sessions.phase=finished`는 최종 사건 완료와 함께 기록한다. 실제 만남·불발 결과는 `story_events.outcome_code`를 기준으로 이후 서사에 전달한다.

홈의 미확인 알림 수는 `read_at IS NULL`인 행을 센다. 목록 조회에는 읽음 상태를 유지하고, 홈에서 확인하면 해당 알림의 `read_at`을 저장한다. 메신저의 읽음 위치와 사건의 참여 여부는 각 화면의 별도 행동으로만 바뀐다.

데이트 게시물은 작성자 본인의 해당 약속에 대한 실제 준비·현장·종료 관찰과 사건 참여·결과를 검증한 후, NPC가 공개를 선택한 내용만 저장한다. 피드는 `published_at <= game_time`인 공개 게시물을 읽고 작성자, 게임 시각, 글, 선택적 이미지 경로를 반환한다. 관찰은 게시 가능 여부를 검증하는 데 사용한다. [SNS 화면 설계](frontend/screen_design/05_SNS.md)

## 5. NPC 내부 상태와 외부 연동

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `game.npc_states` | `session_id uuid`, `npc_actor_id uuid`, `emotion jsonb`, `version bigint` | PK `(session_id, npc_actor_id)`. 상태 버전은 1에서 시작한다. |
| `game.npc_relationships` | `session_id uuid`, `npc_actor_id uuid`, `target_actor_id uuid`, `trust text`, `closeness text`, `intent text`, `unresolved_issues jsonb`, `basis_memory_seq bigint?` | PK `(session_id, npc_actor_id, target_actor_id)`. 같은 세션의 서로 다른 인물이며, 방향별로 별도의 관계 인식을 기록한다. 근거가 있으면 소유 NPC의 기억을 참조한다. |
| `game.npc_goals` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `kind text`, `target_actor_id uuid?`, `description text`, `status text`, `basis_memory_seq bigint?` | PK `id`. `kind`는 `personal`, `relationship`이다. 관계 목표는 대상이 필요하다. 상태는 `active`, `on_hold`, `completed`, `abandoned`다. |
| `game.npc_memories` | `session_id uuid`, `npc_actor_id uuid`, `seq bigint`, `kind text`, `statement_kind text`, `content text`, `importance smallint`, `observed_at timestamp`, `source_item_id uuid?`, `source_event_id uuid?`, `source_proposal_id uuid?`, `from_seq bigint?`, `through_seq bigint?`, `dedupe_key text` | PK `(session_id, npc_actor_id, seq)`, UQ `(session_id, npc_actor_id, dedupe_key)`. 유형은 `observation`, `reflection`, `plan`이다. `statement_kind`는 사실, 전달받은 주장, 해석, 의도에 각각 `fact`, `reported_claim`, `interpretation`, `intention`을 사용한다. 중요도는 0 이상이다. 처리 범위는 성공한 `reflection`에만 기록한다. 참조가 있는 콘텐츠는 소유 NPC가 실제로 알 수 있는 범위에서 기록한다. |
| `game.npc_memory_sources` | `session_id uuid`, `npc_actor_id uuid`, `memory_seq bigint`, `source_seq bigint` | 네 열이 PK다. 두 순번 모두 같은 NPC의 기억을 참조한다. 근거 순번은 결과 순번보다 작다. 성찰이나 계획의 근거가 여러 건일 때 한 건씩 연결한다. |
| `game.npc_daily_scenarios` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `game_date date`, `scenario jsonb`, `created_at timestamptz` | PK `id`, UQ `(session_id, npc_actor_id, game_date)`. 감독이 인물에게 전달한 당일 시나리오를 저장한다. |
| `game.npc_day_plans` | `id uuid`, `session_id uuid`, `npc_actor_id uuid`, `game_date date`, `scenario_id uuid?`, `version integer`, `basis_state_version bigint`, `effective_from_game timestamp`, `is_current boolean`, `created_at timestamptz` | PK `id`, UQ `(session_id, npc_actor_id, game_date, version)`. 날짜별 현재 계획은 NPC당 최대 한 건이다. 시나리오가 있으면 같은 NPC·날짜의 행을 참조한다. 적용 시작 시각을 기록해 중간에 일과가 바뀐 슬롯의 이전 계획을 재현한다. |
| `game.npc_plan_slots` | `session_id uuid`, `plan_id uuid`, `hour smallint`, `activity text`, `contact_mode text`, `can_meet boolean`, `intent jsonb?` | PK `(session_id, plan_id, hour)`, `hour`는 0~23이다. `contact_mode`는 `normal`, `brief`, `defer`다. 하루 계획을 활성화할 때 24개 슬롯과 확정 약속의 반영 여부를 검증한다. |

NPC 소유 상태·관계·목표·기억은 `(session_id, npc_actor_id)`로 조회한다. 메시지 수신 시 전달 기록과 메시지 속 주장을 구분한다. `source_item_id`로 원문을 추적할 수 있게 하고, 직접 참여한 사건과 다른 인물에게 들은 이야기는 관찰 유형을 구분해 저장한다. 감독에게는 공개 가능한 사건·행동 요약을, 데이트 도우미에게는 만남 가능 여부와 공유된 선호를 전달한다.

날짜와 NPC별로 감독 시나리오를 확정한 뒤 해당 NPC의 목표와 일과를 만든다. 성공한 재계획은 이전 계획의 지나간 시간과 확정 약속을 보존하고 현재 슬롯의 남은 구간과 미래 일과를 바꾼다. 새 계획의 슬롯 24개를 검증한 다음 한 트랜잭션에서 현재 버전을 교체한다. 생성에 실패하면 해당 날짜의 유효 계획을 유지하거나 고정 일과와 확정 약속을 반영한 기본 계획을 활성화한다.

메모리 본문과 출처는 `game.npc_memories`에 저장한다. `game.npc_memory_embeddings`는 `(session_id, npc_actor_id, memory_seq)`를 PK와 원본 기억 FK로 사용하며, `embedding public.vector(1536)`, `model text`, `created_at timestamptz`를 저장한다. 모델은 `text-embedding-3-small`이고, 원본 기억이 삭제되면 임베딩도 삭제된다.

기억을 저장하는 트랜잭션에서 `integration.game_jobs`에 임베딩 작업을 추가한다. 작업자는 외부 호출 후 임대 토큰을 확인하고 벡터와 완료 상태를 함께 저장한다. 기존 기억은 마이그레이션 이후 백필 명령으로 큐에 추가한다.

의미 검색은 세션과 NPC로 먼저 범위를 좁히고, 코사인 거리가 가까운 순서로 최대 8건을 읽는다. 거리가 같으면 큰 기억 순번이 먼저다. 질의를 임베딩할 수 없거나 저장한 벡터가 없으면 같은 NPC의 최근 기억을 읽는다. 성찰의 처리 범위는 아래 순번 규칙을 따른다. [임베딩 모델](https://developers.openai.com/api/docs/guides/embeddings) · [pgvector 검색](https://github.com/pgvector/pgvector#filtering)

### 성찰 저장과 조회

1. 성찰 조건을 충족하면 같은 세션·NPC의 최신 성공 성찰 결과에서 `through_seq`를 읽어 이번 `from_seq`로 사용한다. 첫 성찰의 `from_seq`는 `0`이다. 이때 커밋된 마지막 관찰의 `seq`를 이번 `through_seq`로 확정한다. `kind='observation'`이고 `from_seq < seq <= through_seq`인 모든 행이 처리 대상이다. 기억 순번은 NPC 상태 행을 잠근 트랜잭션에서 부여해, 이후 기록되는 관찰이 확정 범위 뒤의 번호를 받도록 한다.
2. 저장할 때 NPC 상태 행을 잠근 상태에서 작업 임대 토큰, 상태 버전, 직전 성공 결과의 `through_seq`가 시작 때와 같은지 확인한다. 성공한 결과 한 건, 처리 범위, `npc_memory_sources`의 근거, 감정·관계·목표 변경, 상태 버전 증가와 작업 완료를 같은 트랜잭션에서 반영한다. 상태 변경이 없어도 결과와 범위를 저장하고 버전을 증가시킨다. 실패하거나 시작 조건이 달라진 작업의 관찰은 최신 성공 범위를 기준으로 다음 시도에서 조회한다.
3. `reflection`은 `from_seq`와 `through_seq`가 모두 필수이며 `from_seq >= 0`, `from_seq < through_seq`, `through_seq < seq`를 만족한다. 다른 기억 유형의 범위 열은 NULL이다. 근거에는 처리 범위보다 오래된 기억도 연결할 수 있다.

모든 조회는 `(session_id, npc_actor_id)`를 기준으로 한다.

| 조회 대상 | 기준 |
|---|---|
| 마지막 성공 성찰 결과 | `kind='reflection'` 중 `seq`가 가장 큰 행을 읽는다. |
| 마지막 성찰에서 처리한 관찰 | 마지막 결과의 범위에서 `kind='observation'`과 `from_seq < seq <= through_seq`를 적용한다. |
| 다음 성찰의 미처리 관찰 | `kind='observation'`에서 마지막 성공 결과의 `through_seq`보다 큰 `seq`를 읽는다. 성공 결과가 없으면 `0`을 사용한다. |

### 외부 연동 작업

| 테이블 | 열과 타입 | 키와 저장 규칙 |
|---|---|---|
| `integration.game_jobs` | `id uuid`, `session_id uuid`, `kind text`, `dedupe_key text`, `payload jsonb`, `status text`, `attempt_count integer`, `run_after timestamptz?`, `lease_until timestamptz?`, `lease_token uuid?`, `last_error_code text?`, `created_at timestamptz` | PK `id`, UQ `(session_id, kind, dedupe_key)`, FK `session_id` → `game.game_sessions(id)`. 초기 `queued`에는 `run_after`, 실행 중인 `running`에는 만료 시각과 임대 토큰이 필요하다. 다음 게임 구간 대기, 완료, 실패는 각각 `waiting`, `succeeded`, `failed`다. |

작업에는 대상 ID와 게임 날짜, 상태 버전 등 재실행에 필요한 인자를 저장한다. 호출할 때 작업의 세션 범위와 대상 소유권을 검증하고 `game`에서 필요한 범위만 읽어 요청을 구성한다. 메시지, 장면, 관찰과 성찰 등 검증을 마친 결과는 해당 `game` 테이블에 커밋하고, 같은 트랜잭션에서 실행 완료를 기록한다.

## 6. 주요 테이블 관계

아래 관계의 엔티티는 `game`에 속하며, `INTEGRATION_GAME_JOBS`만 `integration.game_jobs`를 가리킨다.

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
    GAME_SESSIONS ||--o{ INTEGRATION_GAME_JOBS : "외부 연동 작업"
```

## 7. 인덱스와 트랜잭션 경계

같은 세션을 넘어 대화방·장면·NPC 소속까지 확인해야 하는 참조는 아래 복합 FK로 둔다.

| 출발 열 | 참조 대상 열 |
|---|---|
| `game.game_sessions(id, current_game_date)` | `game.game_days(session_id, game_date)` |
| `game.conversations(session_id, id, last_read_seq)` | `game.conversation_items(session_id, conversation_id, seq)` |
| `game.conversation_items(session_id, conversation_id, reply_to_item_id)` | `game.conversation_items(session_id, conversation_id, id)` |
| `game.conversation_items(session_id, conversation_id, proposal_id)` | `game.appointment_proposals(session_id, conversation_id, id)` |
| `game.conversation_items(session_id, conversation_id, event_id)` | `game.story_events(session_id, conversation_id, id)` |
| `game.appointment_proposals(session_id, conversation_id, candidate_id)` | `game.date_candidates(session_id, conversation_id, id)` |
| `game.appointment_reservations(session_id, proposal_id, starts_at)` | `game.appointment_proposals(session_id, id, starts_at)` |
| `game.story_events(session_id, id, current_scene_no)`, 결과 장면도 동일 | `game.event_scenes(session_id, event_id, scene_no)` |
| `game.event_decisions(session_id, event_id, scene_no, choice_id)` | `game.event_choices(session_id, event_id, scene_no, id)` |
| `game.sns_posts(session_id, author_actor_id, source_memory_seq)` | `game.npc_memories(session_id, npc_actor_id, seq)` |
| `game.npc_day_plans(session_id, npc_actor_id, game_date, scenario_id)` | `game.npc_daily_scenarios(session_id, npc_actor_id, game_date, id)` |

위 참조 대상 열 조합에 기존 PK 또는 UQ가 없으면 같은 열 조합으로 UQ를 추가한다. 예를 들어 예약은 `(session_id, id, starts_at)`, 타임라인 카드는 `(session_id, conversation_id, id)`로 약속을 참조하므로 두 조합을 각각 등록한다.

| 대상 | 인덱스 또는 제약 | 사용 흐름 |
|---|---|---|
| `game.session_actors` | 부분 유일 `(session_id) WHERE kind = 'player'`, UQ `(session_id, definition_id)` | 세션당 하나의 플레이어와 캐릭터별 NPC 중복 방지 |
| `game.chat_windows` | 부분 유일 `(session_id) WHERE status = 'open'`, `(session_id, opened_at DESC)` | 대화 구간 개방 및 마감 시점 조회 |
| `game.conversation_items` | UQ `(session_id, conversation_id, seq)`, 부분 유일 `(session_id, client_request_id) WHERE client_request_id IS NOT NULL`, `(session_id, conversation_id, sent_at DESC, seq DESC)` | 내역, 읽음, 재시도, 최근 활동 |
| `game.appointment_proposals` | 부분 유일 `(session_id, conversation_id) WHERE status = 'pending'`, 부분 유일 `(session_id, client_request_id) WHERE client_request_id IS NOT NULL`, `(session_id, starts_at, id)` | 미결 카드, 재시도, 일자별 약속 |
| `game.appointment_reservations` | PK `(session_id, actor_id, starts_at)`, `(session_id, proposal_id)` | 참여자의 시간 충돌 검사 및 카드 조회 |
| `game.story_events` | `(session_id, status, occurs_at, event_order)`, 부분 유일 `(session_id) WHERE kind = 'ending'`, UQ `(session_id, proposal_id)` | 도래 사건, 최종 에피소드, 약속별 사건 |
| `game.notifications`, `game.sns_posts` | 각각 `(session_id, occurred_at DESC, id DESC)`, `(session_id, published_at DESC, id DESC)`, 알림에 부분 인덱스 `(session_id) WHERE read_at IS NULL` | 최신순 커서와 미확인 알림 수 |
| `game.npc_day_plans` | 부분 유일 `(session_id, npc_actor_id, game_date) WHERE is_current` | 현재 NPC 일과 버전 |
| `integration.game_jobs` | 부분 인덱스 `(run_after, id) WHERE status = 'queued'`, 부분 인덱스 `(lease_until, id) WHERE status = 'running'` | 실행할 작업 선택과 재시작 이후 작업 회수 |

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

1. DB 초기화에서 `game`, `integration`, `vector`와 앱 계정을 준비한다. Alembic은 `integration.alembic_version`에 이력을 기록한다.
2. `0001`은 세션·날짜·인물·대화 구간·대화방과 외부 작업 큐를 생성한다.
3. `0002`는 메신저 타임라인과 홈 알림을, `0003`은 NPC 상태·기억·일과를 생성한다.
4. `0004`는 약속·예약·사건·장면·선택지를 생성하고 타임라인과 사건 참조를 연결한다. `0005`는 공개 SNS를 생성한다.
5. `0006`은 기억 임베딩 테이블을 생성한다. 기존 기억의 임베딩 작업은 업그레이드 후 백필한다.

### 대화 구간과 성찰 검증 사례

| 사례 | 기대 결과 |
|---|---|
| 대화 구간 시작이 `0`, `18`, `23` | 게임 구간은 각각 00:00~01:00, 18:00~19:00, 23:00~다음 날 00:00이다. 재접속해도 진입 시 기록한 실제 60분 마감이 적용된다. 마감 직전 요청은 접수할 수 있고 마감 시각부터 입력이 닫힌다. |
| 지난 성찰이 9번까지 처리했고, 이번 성찰이 10·11번을 읽는 도중 12번 관찰 도착 | 성공 결과 한 건의 범위는 `(9, 11]`이다. 마지막 성찰의 처리 관찰은 10·11번이며, 다음 성찰은 12번을 읽는다. |
| 성찰 실패 후 재시도 | 조회되는 최신 성공 결과와 처리 위치는 실패 전과 동일하다. 재시도는 성공 범위 뒤의 미처리 관찰을 읽는다. |
| 동일 NPC의 같은 범위를 두 작업이 처리 | 결과 한 건만 커밋된다. 다른 작업은 최신 성공 범위를 읽어 후속 처리 여부를 판단한다. |

## 9. 화면별 데이터 및 API 점검

아래 경로는 `/api/game/sessions/{session_id}` 뒤에 붙는다. `GET` 세션 응답은 최초 세션 생성 응답과 같은 형태를 사용한다.

| 화면 | 데이터와 API | 구현 확인 기준 |
|---|---|---|
| [메인](frontend/screen_design/01_Main.md) | `game_sessions`, `game_days`, `chat_windows`, `notifications` · 세션 조회, `/notifications` | 앱 진입과 복귀, 날짜·게임 시각, 대화 상태와 남은 시간, 홈 알림, 저장 세션 재개를 지원한다. 현재 세션 ID는 클라이언트에서 보존하고 상태는 서버에서 조회한다. |
| [메신저](frontend/screen_design/02_Messenger.md) | `conversations`, `conversation_items`, `session_actors`, `appointment_proposals` · `/messenger/conversations`와 각 대화방의 내역·읽음·프로필·제안 API, `/appointments/{proposal_id}/decision` | 최근 활동과 대화별 읽음·입력 잠금, 선제 연락·지연 답장, 프로필과 음악, 약속 카드의 상태 변화, 사건 진입을 지원한다. |
| [데이트 도우미](frontend/screen_design/03_Date_Planner.md) | `date_venues`, `session_actors`, `date_candidates`, 현재 일과 및 예약 · `/date-planner/candidates`와 메신저 약속 등록 | 같은 인물에 대해 조건 수정, 추가 질문, 후보 없음, 후보를 골라 카드 보내기를 지원한다. 후보 조회와 카드 등록의 대화 시간 조건을 각각 적용한다. |
| [캘린더](frontend/screen_design/04_Calendar.md) | `appointment_proposals`, `appointment_reservations` · `/calendar/appointments?date=…` | 선택 날짜의 확정·진행·완료 약속을 시작 시각순으로 표시하고 빈 날짜는 빈 배열을 반환한다. |
| [SNS](frontend/screen_design/05_SNS.md) | `sns_posts`, `npc_memories`, `event_participants` · `/sns/posts` | 사진이 없는 일상 글을 포함해 공개 글만 최신순으로 표시한다. 실제 경험과 공개 의사가 확인된 데이트 관련 글을 게시한다. |
| [잠금 및 PIN](frontend/screen_design/06_Lock.md) | 세션의 `game_date`, `game_time` · 화면에서 6자리 PIN 시뮬레이션 상태 관리 | 날짜와 시계를 표시하고 `잠금 해제`를 거쳐 PIN 화면을 연다. 오입력과 취소를 처리하고 성공하면 홈으로 이동한다. 고정 키 JWT는 API 접근에 사용한다. |
| [취침](frontend/screen_design/07_Bedtime.md) | `game_days`, `game_sessions` · `/days/{game_date}/end`, `/days/{game_date}/start` | 종료 상태를 재조회하고 대기 사건을 처리한 뒤 다음 날이나 엔딩으로 이동한다. 23시 구간의 자정 경계에서도 세션의 `game_date`를 종료한다. |
| [사건 참여](frontend/screen_design/08_Event.md) | `story_events`, `event_scenes`, `event_choices`, `event_decisions`, `event_participants` · `/events/{event_id}`와 `/choice`, `/continue` | 장소·시각·대사·선택지를 표시한다. 메신저와 별도 장면이 같은 사건 상태를 사용하고, 재접속 시 확정된 결과를 복원한다. |
| [최종 에피소드 및 엔딩](frontend/screen_design/09_Ending.md) | `story_events`, `event_scenes`, `event_choices`, `event_decisions`, `game_sessions` · `/ending`, `/ending/choice`, `/ending/complete` | 12월 25일 종료 후 만남 성사·불발과 최종 선택 유무에 맞는 결과를 보여 주고, 이야기 마치기를 재요청해도 같은 완료 상태를 반환한다. |
