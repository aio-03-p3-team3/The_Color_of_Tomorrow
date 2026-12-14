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

게임 구조는 [게임 시스템 설계](game_system.md), EC2와 CI/CD 계획은 [배포 문서](deploy.md)를 참고한다.
