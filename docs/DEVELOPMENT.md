# 개발 문서

로컬 개발과 AWS EC2 팀 테스트 배포에 Docker Compose를 사용한다. 이 문서는 애플리케이션과 배포 설정을 추가할 때 따를 구조와 실행 기준을 정의한다.

## 권장 기술 스택

| 영역 | 권장 기술 | 적용 목적 |
|---|---|---|
| 클라이언트 | React + TypeScript + Vite | 모바일 웹 스마트폰 UI, 앱 및 대화 상태 |
| UI 컴포넌트 | shadcn/ui | 버튼, 다이얼로그 등 공통 UI 컴포넌트 구성 |
| 애니메이션 | Motion | 화면 전환 및 UI 애니메이션 |
| API 서버 | Python + FastAPI | 세션, 메시지, 시간 진행, 사건·약속 API |
| 스키마 | Pydantic | 구조화 출력, 도구 입력, 명령 검증 |
| 에이전트 워크플로 | LangGraph | 상태 기반 분기, 작업 위임, 재시도, 승인 대기 및 재개 |
| LLM | 구조화 출력과 도구 호출을 지원하는 모델 | 인물 판단, 성찰, 시간 계획, 사건 구성 |
| 임베딩 | 한국어 의미 검색을 지원하는 모델 | 관련 기억 검색 |
| DB | PostgreSQL + pgvector | 세션·상태·사건·기억 영속화, 벡터 검색 |
| ORM / 마이그레이션 | SQLAlchemy + Alembic | 트랜잭션 및 스키마 관리 |
| 메시지 전달 | HTTP + SSE 또는 요청 기반 갱신 | 응답 및 상태 변화의 순차 표시 |
| 테스트 | Vitest, pytest | 프런트엔드 컴포넌트와 백엔드 규칙·계약 테스트 |
| 린팅 / 포매팅 | Ruff, Biome | 컨벤션 일관성 |
| 로컬 개발 환경 | Docker Compose | API,DB,Frontend 이미지화 및 서버 제공 |
| 지속적 통합 (CI) | GitHub Actions | 푸시 및 풀 리퀘스트 시 테스트와 린트 자동 실행 |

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
│   ├── package.json         # Biome 검사·포매팅 명령
│   ├── biome.json           # JS·TS 소스와 테스트 범위 및 규칙
│   ├── package-lock.json
│   ├── vite.config.ts
│   ├── tests/                # Vitest
│   └── src/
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

공통 `compose.yaml`은 `frontend`, `api`, `db` 서비스를 정의한다. `compose.dev.yaml`은 Vite 및 FastAPI 개발 서버, 소스 마운트와 로컬 포트를 추가한다. API와 DB는 각각 `/api/health`와 `pg_isready` 기반 헬스 체크를 제공한다. 프런트엔드 헬스 체크는 Vite 서버 응답을 검사한다. 개발 설정은 `127.0.0.1:5173`, `127.0.0.1:8000`만 호스트에 게시한다. PostgreSQL 데이터는 Compose 볼륨에 저장한다.

## 린팅과 포매팅

Biome과 Ruff는 파일을 먼저 include한 뒤 생성 파일과 마이그레이션을 exclude한다. Biome은 `frontend/src/`와 `frontend/tests/`의 JS·TS 파일을 대상으로 하며, Ruff는 `backend/app/`과 `backend/tests/`의 Python 파일을 대상으로 한다. 두 도구 모두 안정된 린트 규칙 전체에서 시작한다. Biome에서는 TypeScript가 이미 확인하는 import export 오류와 React Native 전용 텍스트 검사를 제외한다. Ruff에서는 프로젝트에서 저작권 헤더를 요구하지 않고, 서로 상충하거나 포매터와 중복되는 규칙을 제외한다. 각 예외 이유는 도구 설정에 함께 기록한다. Biome nursery와 Ruff preview 규칙은 활성화하지 않는다.

```sh
make lint                 # Biome + Ruff 린트
make lint-fix             # 적용 가능한 린트 수정 적용
make format-check         # Biome + Ruff 포맷 검사
make format               # Biome + Ruff 포맷 적용
make typecheck            # TypeScript 검사
make test                 # Vitest 실행
make check                # lint + format-check + typecheck + test
```

프런트엔드와 백엔드 명령은 `make lint-frontend`, `make lint-backend`, `make format-frontend`, `make format-backend`, `make test-frontend`처럼 각각 실행할 수도 있다. 백엔드 테스트는 테스트 의존성과 테스트 코드가 마련된 뒤 `test`에 연결한다.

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
