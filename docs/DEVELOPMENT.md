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
| 프런트엔드 | React 19, TypeScript, Vite, Tailwind CSS v4, Node.js 24, npm | 데스크톱 웹 화면과 로컬 개발·빌드 |
| 백엔드 | Python 3.12 이상, uv, FastAPI, Uvicorn, Pydantic Settings | 고정 시나리오의 세션 생성·조회, 장면 진행, 선택 제출 API |
| 인증 | PyJWT, HS256 | 고정 키의 JWT 교환과 게임 API의 Bearer 인증 |
| DB | PostgreSQL 17, psycopg 3, SQLAlchemy 2, Alembic, SQLite | Compose는 PostgreSQL, 단독 로컬 실행은 기본적으로 SQLite에 세션 저장 |
| 개발 도구 | Docker Compose, Make, Biome, Ruff, Vitest, pytest | 로컬 실행, 린트·포맷, 테스트 도구. 일부 기존 백엔드 테스트는 삭제된 기능을 참조함 |

### 채택 및 구현 예정

| 영역 | 기술 | 적용 범위 |
| --- | --- | --- |
| 에이전트 실행 | LangGraph `StateGraph` | Director·Screenwriter·Actor·Analysis 실행, 플레이어 선택 대기와 진행 재개 |
| 모델 연동 | LangChain | 모델 호출, 프롬프트 구성, 구조화된 출력, 기억용 임베딩 인터페이스에 사용 |
| 캐릭터 기억 검색 | PostgreSQL + pgvector | 세션과 캐릭터로 조회 범위를 제한하고, 관련 장기 기억을 찾아 다음 발화에 제공 |
| 시나리오와 저장 | PostgreSQL, JSONB, Alembic | 시나리오 버전과 이벤트, 대사·선택지 단계, 캐릭터 상태와 기억, 수동 스냅샷 저장 |
| 개발용 호출 모니터 | SSE(Server-Sent Events), FastAPI, React | 선택한 세션의 에이전트 호출 시작·완료·실패를 개발용 패널에 실시간 전달 |
| 팀 테스트 배포 | GitHub Actions, AWS EC2·ECR·SSM, Nginx | CI 검사, 이미지 빌드·배포, 팀 테스트 환경 운영. [배포 계획](deploy.md) |

#### 모델 연동

애플리케이션의 모델 호출은 [LangChain의 모델 인터페이스](https://docs.langchain.com/oss/python/langchain/models)를 통해 구현한다. OpenAI 모델을 사용할 경우 [`langchain-openai` 연동](https://docs.langchain.com/oss/python/integrations/chat/openai)을 사용한다. 모델 공급자와 대화·임베딩 모델은 구현 시 확정한다. 현재 매니페스트에 남은 직접 `openai` 의존성은 LangChain 연동을 적용할 때 정리한다.

#### SSE와 인증

개발용 호출 모니터의 서버 스트림은 [SSE](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events) 형식(`text/event-stream`)을 사용한다. 프런트엔드는 `fetch` 요청에 기존 `Authorization: Bearer <token>` 헤더를 붙이고 [응답 스트림](https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API/Using_Fetch#streaming_the_response_body)에서 이벤트를 읽는다. 모니터 UI와 스트림 경로는 개발 환경에서만 활성화한다.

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

Python 3.12 이상과 uv를 준비한다. 루트의 `.env.example`을 `.env`로 복사하고 `API_ACCESS_KEY`와 `JWT_SECRET_KEY`에 서로 다른 값을 설정한다. 두 값은 각각 `openssl rand -hex 32`로 생성할 수 있으며, JWT 서명 키는 최소 32바이트여야 한다. 별도 DB 설정 없이 실행하면 진행 상태는 로컬 `game-sessions.db`에 저장된다.

```sh
make install-backend
uv run --project backend --env-file .env uvicorn app.main:app --reload
```

[Swagger UI](http://127.0.0.1:8000/docs)에서 요청과 응답 형식을 확인할 수 있다. Compose로 실행할 때는 같은 `.env`를 두고 `make dev-up`을 실행한다. Compose는 PostgreSQL에 세션 테이블을 마이그레이션한 다음 서비스를 시작한다.

| 메서드와 경로 | 동작 |
| --- | --- |
| `GET /api/health` | API 상태 확인 |
| `POST /api/auth/token` | `{"key":"<API_ACCESS_KEY>"}`를 보내 JWT 발급 |
| `POST /api/game/sessions` | 새 게임 생성. 재시도에는 같은 UUID `client_request_id`를 사용 |
| `GET /api/game/sessions/{session_id}` | 현재 장면과 선택지 또는 엔딩 조회 |
| `POST /api/game/sessions/{session_id}/advance` | 현재 `revision`을 보내 다음 장면으로 이동 |
| `POST /api/game/sessions/{session_id}/choices` | 현재 `revision`과 선택지의 `choice_id`를 보내 결과 조회 |

게임 API에는 발급 응답의 `access_token`을 `Authorization: Bearer <access_token>` 헤더로 보낸다. Swagger에서는 **Authorize**를 열고 토큰 값만 붙여 넣는다. `JWT_EXPIRE_SECONDS` 기본값은 3600초이며, 만료되면 같은 키로 토큰을 다시 발급받는다. `JWT_SECRET_KEY`는 서버 설정에만 둔다.

프런트엔드는 새 게임 응답의 `id`를 저장해 이어하기에 사용한다. 응답의 `status`는 `reading`, `awaiting_choice`, `ended` 중 하나다. `reading`이면 대사를 다 읽은 뒤 다음 장면을 요청하고, `awaiting_choice`면 `scene.choices`에서 고른 항목을 제출한다. 이미 반영된 요청을 같은 `revision`으로 다시 보내면 `409`가 반환되므로 현재 세션을 다시 조회한다.

현재 인증은 고정 키를 사용하는 단일 플레이어용이다. 카페에서 정한 데이트 상대와 크리스마스 고백 대상으로 커플·거절·싱글 엔딩을 확인할 수 있다. 기존 백엔드 테스트는 삭제된 메신저·캘린더 모듈을 참조한다.

## 계정 인증 환경변수 (구현 예정)

계정 인증이 적용되면 아래 서버 환경변수를 사용한다. 이메일은 로그인 ID로만 사용하므로 SMTP, 발신 주소, 이메일 인증 토큰 관련 환경변수는 필요 없다.

| 환경변수 | 용도 | 값 또는 기본 동작 |
| --- | --- | --- |
| `DATABASE_URL` | 계정과 게임 세션을 저장하는 DB 연결 | 운영에서는 PostgreSQL 연결 문자열. 로컬과 Compose에서는 기존 DB 설정을 사용한다. |
| `JWT_SECRET_KEY` | 계정 JWT 서명과 검증 | 필수. 서버에만 두는 32바이트 이상의 키 |
| `JWT_EXPIRE_SECONDS` | 계정 액세스 토큰 수명 | 기본 `3600`초 |
| `API_ACCESS_KEY` | 기존 데모용 고정 키 | 계정 가입·로그인에는 필요 없다. |

DB 개발은 [DB 스키마 기준](ARCHITECTURE.md#3-db-스키마-기준)을 따른다. 게임 구조는 [게임 시스템 설계](game_system.md), EC2와 CI/CD 계획은 [배포 문서](deploy.md)를 참고한다.
