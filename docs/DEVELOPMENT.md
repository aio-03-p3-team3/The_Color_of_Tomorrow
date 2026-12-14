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
| `backend/` | 기존 백엔드 설정과 테스트 |
| `docs/` | 개발 가이드, 게임 시스템 설계, [에셋 관리 구조](ASSET_MANAGEMENT.md), 배포 계획 |

## 백엔드 상태

Compose 설정과 백엔드 테스트는 남아 있지만 API 진입점과 DB 마이그레이션은 삭제된 상태다. `make dev-up`은 마이그레이션을 요구하고, `make check`는 삭제된 모듈을 불러오는 백엔드 테스트를 실행하므로 현재 두 명령 모두 완료할 수 없다.

게임 구조는 [게임 시스템 설계](game_system.md), EC2와 CI/CD 계획은 [배포 문서](deploy.md)를 참고한다.
