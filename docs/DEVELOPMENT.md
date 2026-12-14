---
status: ACTIVE
---

# 개발 문서

## 로컬에서 시작하기

Node.js 24, npm, Make를 준비한다. 저장소 루트에서 다음 명령을 실행한다.

```sh
make install-frontend
npm run dev --prefix frontend
```

[http://127.0.0.1:5173](http://127.0.0.1:5173)에서 기본 화면을 확인한다. 이 절차에는 Docker나 루트 `.env`가 필요 없다.

### Storybook

Storybook은 React 컴포넌트를 애플리케이션과 분리해 렌더링하고 확인하는 개발 도구다. 이 저장소는 `@storybook/react-vite`를 사용하며 백엔드 실행 없이 프런트엔드 화면을 미리 볼 수 있다. ([React + Vite 설정](https://storybook.js.org/docs/get-started/frameworks/react-vite), [스토리 작성 형식](https://storybook.js.org/docs/writing-stories))

#### 실행

저장소 루트에서 프런트엔드 의존성을 설치한 뒤 Storybook을 실행한다.

```sh
make install-frontend
npm run storybook --prefix frontend
```

브라우저에서 [http://127.0.0.1:6006](http://127.0.0.1:6006)을 연다. 서버를 종료하려면 실행 중인 터미널에서 `Ctrl+C`를 누른다.

#### 컴포넌트 스토리 추가

컴포넌트 파일 옆에 `<이름>.stories.tsx`를 만든다. [Storybook 설정](../frontend/.storybook/main.ts)은 `frontend/src/**/*.stories.ts`와 `*.stories.tsx`를 자동으로 찾는다. 각 스토리 파일은 컴포넌트 메타데이터를 기본 export로 제공하고, 화면 사례는 이름 있는 export로 추가한다. 이 프로젝트는 `Meta`와 `StoryObj` 타입으로 메타데이터와 사례를 연결한다.

```tsx
import type { Meta, StoryObj } from '@storybook/react-vite';
import { StartScreen } from './StartScreen';

const meta = {
  title: '게임/시작 화면',
  component: StartScreen,
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof StartScreen>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Default: Story = {};
```

`title`은 Storybook 사이드바의 분류 경로이고, `component`는 렌더링할 컴포넌트다. `parameters.layout: 'fullscreen'`은 화면 전체를 쓰는 페이지형 컴포넌트에 사용한다. 컴포넌트에 입력 속성(props)이 있다면 사례별 `args`에 값을 지정해 대표 상태를 보여준다. 전역 CSS는 [미리보기 설정](../frontend/.storybook/preview.ts)에서 불러오므로 스토리마다 공통 스타일을 다시 import하지 않는다. 현재 작성된 예는 [시작 화면 스토리](../frontend/src/features/start-screen/start-screen.stories.tsx)다.

#### 정적 미리보기 빌드

배포하거나 별도 웹 서버에서 확인할 정적 파일은 다음 명령으로 만든다.

```sh
npm run build-storybook --prefix frontend
```

결과물은 기본 출력 경로인 `frontend/storybook-static/`에 생성된다. 이 명령은 정적 미리보기를 만들며 개발 서버를 실행하지 않는다. ([Storybook 빌드 안내](https://storybook.js.org/docs/sharing/publish-storybook))

## 프런트엔드 검사와 빌드

저장소 루트에서 명령을 실행한다.

| 작업 | 명령 |
| --- | --- |
| Biome 린트 | `make lint-frontend` |
| Biome 포맷 검사 | `make format-check-frontend` |
| TypeScript 검사 | `make typecheck` |
| Vitest 테스트 | `make test-frontend` |
| 배포용 빌드 | `npm run build --prefix frontend` |

Biome 검사 범위와 예외는 [frontend/biome.json](../frontend/biome.json)에서 관리한다. 테스트는 `frontend/tests/`에 작성하며, 변경을 감시하려면 `npm run test:watch --prefix frontend`를 실행한다.

## 기술 스택

### 현재 사용 중

| 영역 | 기술 | 적용 범위 |
| --- | --- | --- |
| 프런트엔드 | React 19, TypeScript, Vite, Tailwind CSS v4, Lucide React, Node.js 24, npm | 데스크톱 웹 화면과 로컬 개발·빌드 |
| 백엔드 | Python 3.12 이상, uv, FastAPI, Uvicorn, Pydantic Settings | 고정·생성 시나리오의 세션 생성·조회, 장면 진행, 선택 제출 API |
| 인증 | Argon2id, PyJWT, HS256 | 이메일·비밀번호 로그인과 게임 API의 Bearer 인증 |
| DB | PostgreSQL 17, psycopg 3, SQLAlchemy 2, Alembic, SQLite | Compose는 PostgreSQL, 단독 로컬 실행은 기본적으로 SQLite에 세션 저장 |
| 모델 연동 | LangChain, `langchain-openai` | 생성 장면의 구조화된 에이전트 제안과 모델 응답 검증 |
| 에이전트 실행 | LangGraph `StateGraph`, PostgreSQL 체크포인터 | 생성 장면 진행, 플레이어 선택 대기, 저장 위치에서 재개 |
| 캐릭터 기억 검색 | PostgreSQL + pgvector, LangChain 임베딩 | 같은 세션의 캐릭터별 기억 저장과 관련 기억 회상 |
| 개발용 호출 모니터 API | FastAPI, SSE | 세션 소유자에게 에이전트 호출 상태 전달 |
| 개발 도구 | Docker Compose, Make, Biome, Ruff, Vitest, pytest | 로컬 실행, 린트·포맷, 테스트 도구. 일부 기존 백엔드 테스트는 삭제된 기능을 참조함 |

### 채택 및 구현 예정

| 영역 | 기술 | 적용 범위 |
| --- | --- | --- |
| 시나리오와 저장 | PostgreSQL, JSONB, Alembic | 시나리오 버전과 이벤트, 대사·선택지 단계, 캐릭터 상태와 기억, 수동 스냅샷 저장 |
| 개발용 호출 패널 | React | SSE로 받은 세션의 호출을 플레이 화면에 표시 |
| 팀 테스트 배포 | GitHub Actions, AWS EC2·ECR·SSM, Nginx | CI 검사, 이미지 빌드·배포, 팀 테스트 환경 운영. [배포 계획](deploy.md) |

#### 모델 연동

생성 장면의 모델 인터페이스는 `OPENAI_API_KEY`와 `OPENAI_MODEL`로 [ChatOpenAI](https://docs.langchain.com/oss/python/integrations/chat/openai)를 구성한다. Director, Screenwriter, Actor, Analysis의 응답을 Pydantic 제안 스키마로 검증한다. 두 환경변수는 생성 모델을 구성할 때 필요하다. 고정 시나리오 재생과 시나리오 게시는 모델 설정 없이 실행할 수 있다.

#### SSE와 인증

`APP_ENV=development`에서 세션 소유자가 `GET /api/dev/sessions/{session_id}/agent-calls`를 호출하면 [SSE](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events) 스트림을 받는다. 기존 `Authorization: Bearer <token>`을 사용하고, `agent-call` 이벤트의 `call_id`로 시작·성공·실패를 연결한다. 각 개발 서버 프로세스는 최근 1,024개 이벤트를 유지하며 `Last-Event-ID`로 그 범위에서 재개할 수 있다.

## 저장소 구조

| 경로 | 용도 |
| --- | --- |
| `frontend/src/main.tsx` | React 진입점 |
| `frontend/src/App.tsx` | 데스크톱 웹 비주얼 노벨의 기본 화면 |
| `frontend/src/index.css` | Tailwind CSS v4 진입점 |
| `frontend/vite.config.ts` | Vite와 Vitest 설정 |
| `frontend/tests/` | 화면 테스트 |
| `backend/` | FastAPI 게임 API, 데이터베이스 마이그레이션 |
| `docs/` | 개발 가이드, 게임 시스템 설계, [에셋 관리 구조](ASSET_MANAGEMENT.md), 배포 계획 |

## 게임 API

Python 3.12 이상과 uv를 준비한다. 루트의 `.env.example`을 `.env`로 복사하고 `JWT_SECRET_KEY`를 설정한다. 서명 키는 최소 32바이트이며 `openssl rand -hex 32`로 생성할 수 있다. 이전 데모 세이브를 열려면 별도의 `API_ACCESS_KEY`도 설정한다. 별도 DB 설정 없이 실행하면 API가 로컬 `game-sessions.db`를 마이그레이션한다.

```sh
make install-backend
uv run --project backend --env-file .env uvicorn app.main:app --reload
```

[Swagger UI](http://127.0.0.1:8000/docs)에서 요청과 응답을 확인할 수 있다. Compose에서는 `make dev-up`으로 PostgreSQL 마이그레이션과 서비스 시작을 함께 실행한다. 마이그레이션은 프롤로그를 포함한 첫 번째 시나리오 버전을 게시한다.

| 메서드와 경로 | 동작 |
| --- | --- |
| `GET /api/health` | API 상태 확인 |
| `POST /api/auth/register` | `email`과 `password`로 가입. 비밀번호는 8~128자 |
| `POST /api/auth/login` | `email`과 `password`로 계정 JWT 발급 |
| `POST /api/auth/token` | `key`를 보내 기존 데모 세이브 전용 JWT 발급 |
| `POST /api/game/sessions` | 새 게임 생성. 같은 계정에서 재시도할 때 같은 UUID `client_request_id` 사용. `scenario_id`를 생략하면 기본 시나리오의 최신 게시 버전 사용 |
| `GET /api/game/sessions/latest` | 계정에서 가장 최근에 확정한 지점으로 이어하기 |
| `GET /api/game/sessions/{session_id}` | 지정한 세션의 현재 대사, 선택지 또는 엔딩 조회 |
| `POST /api/game/sessions/{session_id}/advance` | 현재 `revision`을 보내 다음 대사나 선택지로 이동 |
| `POST /api/game/sessions/{session_id}/choices` | 현재 `revision`과 `choice_id`를 보내 선택 확정 |
| `POST /api/game/sessions/{session_id}/snapshots` | 현재 `revision`의 진행 위치, 사건, 캐릭터 상태와 기억 저장 |
| `GET /api/game/snapshots` | 계정의 스냅샷 목록 조회. 저장 시각, 게임 내 날짜와 장면 포함 |
| `POST /api/game/snapshots/{snapshot_id}/restore` | 스냅샷을 같은 계정의 새 세션으로 복원. 재시도에 같은 UUID `client_request_id` 사용 |

게임 API에는 `Authorization: Bearer <access_token>` 헤더를 보낸다. 만료되면 다시 로그인한다. 응답의 `status`가 `reading`이면 다음 대사를 요청하고, `awaiting_choice`면 `scene.choices`에서 고른 항목을 제출한다. 이전 `revision`으로 진행이나 수동 저장을 요청하면 `409`가 반환되므로 현재 세션을 다시 조회한다.

### 시나리오 게시와 테스트

새 버전은 [프롤로그 등록 파일](../backend/app/content/prologue_v1.json)의 형식을 따라 작성한다. 버전별 에셋 카탈로그와 이벤트의 날짜·순서·조건·분기 대상을 포함한다. 도구는 참조를 검증한 뒤 새 버전을 등록하고 게시한다.

```sh
uv run --project backend --env-file .env python -m app.scenarios path/to/scenario.json
```

생성 장면은 이벤트 본문에 `mode: "generated"`와 등록된 `character_ids`를 지정하고, `steps`의 생성 위치에 `{"type": "generate_dialogue", "objective": "다음 만남을 정한다."}`를 넣는다. 선택 지점과 선택 ID는 `decision`에 게시한다. 예제 [생성 장면 시나리오](../backend/tests/fixtures/generated_scene.json)를 게시한 뒤, 출력된 UUID를 새 세션의 `scenario_id`로 전달하면 고정 장면에서 생성 장면으로 넘어간다.

`advance`와 `choices`는 생성 장면에서도 공개 진행 한 건을 반환한다. 새 선택 지점에서는 `awaiting_choice`와 선택지를 반환한다. 모델 설정 없이 생성 지점에 도달하면 `503 GENERATED_DIALOGUE_UNAVAILABLE`을 반환하고 직전 위치를 유지한다.

PostgreSQL에서는 애플리케이션 시작 시 `game` 스키마에서 LangGraph 체크포인터를 초기화한다. 준비한 결과는 리비전별 작업 키로 저장하고, 세션 리비전을 확정하는 트랜잭션에서만 게임 이력에 반영한다. 스냅샷 복원은 새 세션과 새 그래프 스레드에서 저장된 선택 대기 위치를 재구성한다. `TEST_DATABASE_URL`을 마이그레이션한 PostgreSQL 테스트 DB로 지정하면 `uv run --project backend pytest backend/tests/test_generated_game_api.py`로 두 DB에서 검증할 수 있다.

생성 단계의 `required_facts`에는 작성자가 확정한 필수 사건과 관찰자를 지정한다. 선택 반응 분석의 중요도가 0.7 이상이면 확정된 선택과 분석의 근거 사건을 실제 관찰자별로 기억한다. Actor는 같은 세션의 자기 기억에서 코사인 거리, 중요도, 사건 순서로 최대 3개를 회상한다. 필요한 임베딩은 `OPENAI_EMBEDDING_MODEL`로 생성하며, 회상에 실패하면 최근 관찰로 발화를 진행한다. 복원한 세션은 저장된 기억을 가져오고 벡터는 그 세션에서 다시 생성한다.

`DialogueBlock.advance(state)`는 확정 발화 한 건과 다음 호출에 사용할 `DialogueBlockState`를 반환한다. 블록 종료 시 `state.end_reason`을 확인하고, 장면의 결정 지점이나 긴급 상황은 `stop`으로 전달한다. `remaining_turns`에는 블록 시작 시점의 장면 잔여 턴을 넣고, `scene_turn_limit`을 제공하면 장면 턴의 80%에 도달한 시점에 마무리 판단을 위해 상위 그래프로 돌아간다. 기본 정책은 연속 발화 1회, 잘못된 발화 재시도 1회이며, 다음 화자 제안이 유효하지 않으면 Director가 지정한 참여자 순서에서 첫 유효 후보를 선택한다.

대화 서브그래프는 `uv run --project backend pytest backend/tests/test_dialogue_block.py`로 모델 키 없이 검증할 수 있다.

`GeneratedSceneGraph.start`는 장면 계획과 초안의 검증을 거쳐 하나의 생성 장면을 시작한다. 장면별 `thread_id`로 선택을 대기하며, 같은 체크포인터와 ID에 `submit_choice`를 호출하면 반응 블록으로 재개한다. 잘못된 선택은 입력 오류를 붙인 선택지를 다시 반환한다. 기본 장면의 선택 여부가 생성 구간의 일반 결정 지점을 지정한다. 필수 사건은 서버가 제공한 초안의 순서대로 도입 블록 뒤에 확정한다.

장면 생성은 R1에 따라 최대 두 번 수정한 뒤 작성자가 제공한 기본 장면을 사용한다. 선택 분석은 확정된 선택과 반응을 검증하며, R2 한도에 도달하면 모델이 제안한 관계 변경을 보류한다. 게시된 선택지와 사건은 `affection_delta`에 캐릭터 ID별 정수 변화량을 지정할 수 있다. 점수 기반 `ending` 단계에는 `affection_target`을 쓰며, 해당 캐릭터의 점수가 50 이상이면 `matched` 엔딩을 표시한다. 프롤로그 v2는 마이그레이션 `20261222_affection_prologue`로 게시된다.

`make test-backend`는 SQLite API 테스트를 실행한다. 마이그레이션을 적용한 별도 PostgreSQL 테스트 DB를 `TEST_DATABASE_URL`로 지정하면 시나리오와 스냅샷 통합 테스트를 PostgreSQL에서도 실행한다.

## 계정 인증 환경변수

| 환경변수 | 용도 | 값 또는 기본 동작 |
| --- | --- | --- |
| `DATABASE_URL` | 계정과 게임 세션을 저장하는 DB 연결 | 운영에서는 PostgreSQL 연결 문자열. 로컬과 Compose에서는 기존 DB 설정을 사용한다. |
| `JWT_SECRET_KEY` | 계정 JWT 서명과 검증 | 필수. 서버에만 두는 32바이트 이상의 키 |
| `JWT_EXPIRE_SECONDS` | 계정 액세스 토큰 수명 | 기본 `3600`초 |
| `API_ACCESS_KEY` | 기존 데모용 고정 키 | 계정 가입·로그인에는 필요 없다. |

DB 개발은 [DB 스키마 기준](ARCHITECTURE.md#3-db-스키마-기준)을 따른다. 게임 구조는 [게임 시스템 설계](game_system.md), EC2와 CI/CD 계획은 [배포 문서](deploy.md)를 참고한다.
