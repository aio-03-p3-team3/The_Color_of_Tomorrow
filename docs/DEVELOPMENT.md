---
status: ACTIVE
---

# 개발 문서

로컬 개발에는 Docker Compose를 사용한다. 이 문서는 저장소 구조와 로컬 개발·검사 기준을 설명한다. AWS EC2 초기 설정과 CI/CD 계획은 [배포 문서](deploy.md)를 참고한다.

## 기술 스택과 적용 상태

기술 선택을 현재 저장소에 설치·설정된 기반과 제품 기능을 구현하면서 적용할 계획으로 나눈다. `적용됨`은 저장소 설정이나 의존성에서 확인할 수 있고, `계획`은 아직 구현·설치가 끝나지 않았다.

### 현재 저장소에 적용된 기반

| 영역 | 기술 | 역할 |
|---|---|---|
| 프런트엔드 | React, TypeScript, Vite | 모바일 웹 UI 및 개발·빌드 |
| CSS | Tailwind CSS v4 | 유틸리티 기반 스타일링 |
| API 서버 | Python, FastAPI, Pydantic Settings, PyJWT | HTTP API, 환경설정 로딩, JWT 인증 |
| 데이터 저장소 | PostgreSQL, pgvector 이미지 | 관계형 데이터와 벡터 검색 기반 |
| DB·마이그레이션 | SQLAlchemy, psycopg 3, Alembic | DB 트랜잭션과 스키마 변경 관리 |
| 임베딩 | `text-embedding-3-small`, pgvector `vector(1536)` | NPC 소유 기억의 코사인 거리 검색 |
| 개발 환경 | Docker Compose | 프런트엔드, API, DB 로컬 실행 |
| 테스트 | Vitest, pytest | 프런트엔드와 백엔드 API 계약 테스트 |
| 린트·포맷 | Biome, Ruff | 프런트엔드 및 백엔드 코드 검사 |

### 기능 구현과 함께 적용할 계획

| 영역 | 기술 후보 | 적용 목적 |
|---|---|---|
| UI 컴포넌트 | shadcn/ui | 접근성 있는 공통 컴포넌트 구성 |
| 애니메이션 | Motion | 화면 전환과 UI 애니메이션 |
| 에이전트 워크플로 | LangGraph | 상태 기반 분기, 재시도, 승인 대기 및 재개 |
| 언어 모델 | 구조화 출력과 도구 호출을 지원하는 모델 | 인물 판단, 성찰, 시간 계획, 사건 구성 |
| 메시지 전달 | HTTP 및 SSE 또는 요청 기반 갱신 | 응답과 상태 변화 순차 표시 |
| 배포 자동화 | GitHub Actions | 검사·빌드 및 EC2 배포 자동화 |

## 저장소 구조

```text
The_Color_of_Tomorrow/
├── compose.yaml              # frontend, api, db의 공통 설정
├── compose.dev.yaml          # 로컬 빌드, 소스 마운트, 개발 포트
├── compose.prod.yaml         # ECR 이미지, EC2 포트, 시크릿, DB 볼륨
├── .env.example              # 로컬 설정 예시
├── .env.prod.example         # EC2 일반 설정과 시크릿 경로 예시
├── frontend/
│   ├── Dockerfile            # Vite 개발 단계와 정적 빌드 단계
│   ├── .dockerignore
│   ├── package.json          # 프런트엔드 의존성과 실행 명령
│   ├── biome.json            # JS·TS 소스와 테스트 범위 및 규칙
│   ├── package-lock.json
│   ├── vite.config.ts        # Vite, React, Tailwind CSS 플러그인
│   ├── tests/                # Vitest
│   └── src/
│       ├── main.tsx          # React 진입점, 전역 CSS 연결
│       ├── App.tsx
│       ├── index.css         # Tailwind CSS v4 진입점
│       ├── features/         # 메신저, 데이트 도우미, 캘린더, SNS
│       └── shared/           # 공통 UI와 API 클라이언트
├── backend/
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── pyproject.toml       # Ruff 범위, 전체 안정 규칙, 포매팅
│   ├── uv.lock
│   ├── app/
│   │   ├── api/              # FastAPI 라우트와 요청·응답 스키마
│   │   ├── domain/           # 게임 시간, 약속, 캐릭터 상태 규칙
│   │   ├── workflows/        # LangGraph 워크플로
│   │   ├── db/               # SQLAlchemy 모델과 DB 연결
│   │   └── settings.py       # 환경변수와 시크릿 파일 로딩
│   ├── migrations/           # Alembic
│   └── tests/
├── deploy/
│   ├── aws/                  # CloudFormation, EC2 초기화, SSM 명령 문서
│   ├── postgres/init/        # 최초 DB와 pgvector 및 앱 계정 초기화
│   └── scripts/              # 배포, 백업, 복구 스크립트
├── .github/workflows/        # CI와 수동 EC2 배포
└── docs/
```

Compose 공통 파일에서 서비스 이름과 네트워크를 정의하고, 실행할 환경의 파일을 두 번째 `-f` 옵션으로 적용한다. 서비스별 Docker 빌드 컨텍스트는 `frontend/`와 `backend/`로 제한한다. [Compose 파일 병합](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/)

프런트엔드는 Tailwind CSS v4를 `@tailwindcss/vite` 플러그인으로 연결한다. 스타일 진입점인 `frontend/src/index.css`에서 `@import 'tailwindcss';`를 사용하며, v4의 CSS 기반 설정을 사용하므로 기본 유틸리티 사용을 위한 별도 `tailwind.config.js`는 두지 않는다. [Tailwind CSS Vite 설치](https://tailwindcss.com/docs/installation/using-vite)

공통 `compose.yaml`은 `frontend`, `api`, `db` 서비스를 정의한다. `compose.dev.yaml`은 Vite 및 FastAPI 개발 서버, 소스 마운트와 로컬 포트를 추가한다. API와 DB는 각각 `/api/health`와 `pg_isready` 기반 헬스 체크를 제공한다. 프런트엔드 헬스 체크는 Vite 서버 응답을 검사한다. 개발 설정은 `127.0.0.1:5173`, `127.0.0.1:8000`만 호스트에 게시한다. PostgreSQL 데이터는 Compose 볼륨에 저장한다.

## 린팅과 포매팅

Biome과 Ruff는 파일을 먼저 include한 뒤 생성 파일과 마이그레이션을 exclude한다. Biome은 `frontend/src/`와 `frontend/tests/`의 JS·TS 파일을 대상으로 하며, Ruff는 `backend/app/`과 `backend/tests/`의 Python 파일을 대상으로 한다. 두 도구 모두 안정된 린트 규칙 전체에서 시작한다. Biome에서는 TypeScript가 이미 확인하는 import export 오류와 React Native 전용 텍스트 검사를 제외한다. Ruff에서는 프로젝트에서 저작권 헤더를 요구하지 않고, 서로 상충하거나 포매터와 중복되는 규칙을 제외한다. 각 예외 이유는 도구 설정에 함께 기록한다. Biome nursery와 Ruff preview 규칙은 활성화하지 않는다.

```sh
make lint                 # Biome + Ruff 린트
make lint-fix             # 적용 가능한 린트 수정 적용
make format-check         # Biome + Ruff 포맷 검사
make format               # Biome + Ruff 포맷 적용
make typecheck            # TypeScript 검사
make test                 # Vitest + pytest
make check                # lint + format-check + typecheck + test
```

프런트엔드와 백엔드 명령은 `make lint-frontend`, `make lint-backend`, `make format-frontend`, `make format-backend`, `make test-frontend`, `make test-backend`처럼 각각 실행할 수 있다.

## 로컬 개발

루트 Makefile에서 개발 의존성과 Compose 개발 환경을 관리한다. 새 개발 환경에서는 `.env.example`을 루트 `.env`로 복사한 뒤 값을 채운다. 일반적인 작업은 다음과 같다.

```sh
make install       # 프런트엔드와 백엔드 의존성 설치
make dev-up        # Compose 이미지 빌드 후 개발 서비스 시작
make dev-ps        # 서비스 상태 확인
make dev-logs      # 서비스 로그 확인
make check         # 린트, 포맷, 타입, 테스트 통합 확인
make dev-down      # 개발 서비스 중지
```

필요하면 `make dev-build`, `make dev-config`로 이미지 빌드와 Compose 설정 검증을 따로 실행할 수 있다. Compose 프로젝트 이름은 기본 `app-dev`이며 `make dev-up COMPOSE_PROJECT=my-project`처럼 바꿀 수 있다. Vite는 `/api`를 `http://api:8000`으로 전달한다.

프런트엔드 테스트는 `frontend/tests/`에 `*.test.ts` 또는 `*.test.tsx`로 작성한다. `frontend/`에서 `npm test`는 한 번 실행하고, `npm run test:watch`는 파일 변경을 감시한다.

### Compose 구성 추가 후

브라우저는 `http://127.0.0.1:5173`에서 Vite에 접속한다. 브라우저의 `/api` 요청은 Vite가 `http://api:8000`으로 전달하며 경로의 `/api` 접두사를 유지한다. FastAPI는 `db:5432`로 PostgreSQL에 연결한다. DB 데이터는 개발용 Compose 볼륨에 저장한다. [Vite 개발 서버 프록시](https://vite.dev/config/server-options#server-proxy)

Compose 설정을 만든 뒤 전체 개발 스택의 응답을 확인하려면 다음 명령을 사용한다.

```sh
make dev-config
make dev-up
curl --fail http://127.0.0.1:5173/
curl --fail http://127.0.0.1:5173/api/health
make dev-ps
```

## 환경변수

로컬 개발은 루트 `.env` 하나로 관리한다. 환경변수와 비밀값 분리, CI/CD 구성, AWS EC2 초기 설정 및 배포 절차는 [배포 문서](deploy.md)를 참고한다.

## API 계약과 Swagger

`make dev-up`으로 개발 스택을 시작하면 기능별 API 계약을 확인할 수 있다. [Swagger UI](http://127.0.0.1:8000/docs) · [OpenAPI JSON](http://127.0.0.1:8000/openapi.json)

게임 콘텐츠와 플레이 데이터는 PostgreSQL `game`에, 외부 에이전트의 실행·재시도 데이터는 `integration`에 둔다. 새 DB는 Compose 초기화 시 두 스키마를 만든다. 기존 로컬 볼륨에는 아래 명령으로 스키마를 추가할 수 있다. [DB 스키마 설계](05_Database_Schema.md)

```sh
docker compose -p app-dev --env-file .env -f compose.yaml -f compose.dev.yaml exec -T db \
  bash /docker-entrypoint-initdb.d/20-create-app-schemas.sh
```

`make dev-up`은 DB가 준비된 뒤 `make db-upgrade`로 Alembic을 적용한다. API를 Compose 밖에서 실행할 때는 `DATABASE_URL`에 `postgresql+psycopg` 연결 주소를 설정한다. `OPENAI_API_KEY`가 설정되면 작업자가 `text-embedding-3-small`로 임베딩을 생성하고, `OPENAI_MODEL`이 설정되면 NPC 대사와 일과 작성에도 OpenAI를 사용한다.

기존 기억의 임베딩을 생성하려면 마이그레이션을 적용한 뒤 아래 명령으로 작업을 등록한다. 백필은 다시 실행할 수 있다.

```sh
docker compose -p app-dev --env-file .env -f compose.yaml -f compose.dev.yaml exec -T api \
  uv run --no-sync python -m app.workflows.backfill
```

PostgreSQL 통합 테스트는 마이그레이션을 적용한 전용 테스트 DB의 `TEST_DATABASE_URL`을 지정하고 `make test-backend`를 실행한다.

API만 실행할 때는 아래 명령을 사용한다.

```sh
uv sync --project backend --locked
uv run --project backend --env-file .env uvicorn app.main:app --host 127.0.0.1 --port 8000
```

루트 `.env`에 고정 키 `API_ACCESS_KEY`와 JWT 서명 키 `JWT_SECRET_KEY`를 서로 다른 값으로 설정한다. 각각 `openssl rand -hex 32`로 생성할 수 있다. 서명 키는 최소 32바이트이고, 토큰 유효 시간 `JWT_EXPIRE_SECONDS`의 기본값은 3,600초다. 이 인증은 고정 키를 공유하는 단일 플레이어용이다.

1. Swagger의 **인증**에서 `POST /api/auth/token`의 **Try it out**을 누르고 요청 본문 `{"key":"<API_ACCESS_KEY 값>"}`을 실행한다.
2. 응답에서 `access_token`을 복사한다. 화면 상단의 **Authorize**에 토큰 값만 입력하면 Swagger가 `Authorization: Bearer <토큰>`을 보낸다.
3. 기능별 **Responses**에서 성공 스키마와 상태별 오류 예시를 확인한다. `POST /api/game/sessions`에서 세션을 만들고, 반환된 ID로 홈·메신저·날짜 진행을 시험할 수 있다.

모든 오류 본문은 `{"code":"CHAT_WINDOW_CLOSED","message":"현재는 대화 가능 시간이 아닙니다."}` 형식이다. 클라이언트는 `code`로 분기하고 `message`를 표시한다. 토큰이 만료되면 같은 고정 키로 다시 발급받는다.
