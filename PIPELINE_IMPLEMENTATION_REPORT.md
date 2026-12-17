# 파이프라인 구현 결과 보고서

> **The Color of Tomorrow** · 제출용 구현 보고서 3/3
> 기능 구현 검토 기준: `8beef50` 커밋 · 2026-12-17
> 관련 산출물: [멀티 에이전트 아키텍처 설계서](MULTI_AGENT_ARCHITECTURE.md) · [배포 및 장애 복구 보고서](DEPLOYMENT_RECOVERY_REPORT.md)

## 1. 구현 성과

저장소에는 **PR·`main` 갱신마다 실행되는 CI**와 **`main`의 CI 성공 후 EC2 배포 절차를 시작하는 CD**가 구현되어 있다. CI는 프런트·백엔드의 정적 검사, 테스트, 프런트 빌드를 하나의 품질 게이트로 묶는다. CD는 커밋별 릴리스 전송, 컨테이너 상태 확인, 이전 릴리스 재기동, 외부 HTTPS 점검, SNS 알림 단계를 연결한다.

제출 기준 커밋 `8beef50`의 [CI 실행 #49964046092](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092)은 성공했다. 검사 결과를 바탕으로 CD가 시작되는 연결도 실행 기록에서 확인했다. 배포 단계별 관측 결과는 5절에 별도로 정리했다.

## 2. 코드에서 운영까지의 경로

```mermaid
flowchart LR
    A[Pull request / main push] --> B[CI: 의존성 잠금 설치]
    B --> C[Make check: lint·format·type·test]
    C --> D[프런트 프로덕션 빌드]
    D -->|main 성공 이벤트| E[Deploy workflow]
    E --> F[SSH 설정·커밋 아카이브 업로드]
    F --> G[EC2 Compose 빌드·마이그레이션·기동]
    G --> H[내부 HTTPS 상태 확인]
    H --> I[외부 HTTPS 상태 확인]
    G -->|내부 실패| J[이전 릴리스 재기동]
    E -->|실패| K[SNS 알림 단계]
```

CI와 CD 정의는 각각 [`.github/workflows/ci.yaml`](.github/workflows/ci.yaml), [`.github/workflows/deploy.yaml`](.github/workflows/deploy.yaml)이다. 서버에서 실행되는 배포 로직은 [`deploy/ec2/deploy.sh`](deploy/ec2/deploy.sh), 서비스 토폴로지는 [`compose.prod.yaml`](compose.prod.yaml)에 있다.

## 3. CI 파이프라인 상세

### 트리거와 실행 환경

- `pull_request`와 `main` 대상 `push`에서 CI가 실행된다.
- `ubuntu-24.04` 러너에 Node.js 24와 Python 3.12를 설치한다.
- 프런트엔드는 `package-lock.json`을 기준으로 `npm ci`, 백엔드는 `uv.lock`을 기준으로 `uv sync --locked`를 사용한다. 러너는 npm·uv 캐시를 활용한다.
- `make check`는 아래 검사를 순서대로 호출한다. 어느 단계든 실패하면 뒤 단계와 배포 성공 이벤트가 차단된다.
- 동일 브랜치의 오래된 CI 실행은 `concurrency` 설정으로 취소할 수 있다.

| 품질 게이트 | 실제 명령과 대상 | 확인 목적 |
| --- | --- | --- |
| 코드 린트 | `npm run lint --prefix frontend`, `uv run --project backend ruff check` | 프런트·백엔드 코드 규칙 위반 탐지 |
| 포맷 검사 | `npm run format:check --prefix frontend`, `uv run --project backend ruff format --check` | 변경 파일의 형식 일관성 |
| 정적 타입 | `npm run typecheck --prefix frontend` | TypeScript 타입 오류 탐지 |
| 자동 테스트 | `npm test --prefix frontend`, `uv run --project backend pytest backend/tests` | UI 동작, API 계약, 게임 규칙과 장애 처리 회귀 탐지 |
| 배포용 화면 빌드 | `npm run build --prefix frontend` | TypeScript 검사 후 Vite 산출물 생성 가능성 확인 |

백엔드 테스트에는 장면 그래프, 대사 블록, 가드레일, 생성 게임 API, 저장·복원, 시나리오와 API 계약을 확인하는 파일이 포함된다. 프런트엔드에는 게임 화면, 입력, 저장 목록, 운영 화면 등을 검사하는 Vitest 테스트가 있다. 이처럼 사용자 경험과 게임 규칙을 같은 CI 실행에서 검증한다.

## 4. CD 파이프라인 상세

배포 워크플로는 `workflow_run`으로 `main`의 CI 완료를 받고, 결론이 `success`일 때 배포 작업을 실행한다. 운영자는 `workflow_dispatch`로도 시작할 수 있다. 작업 제한 시간은 30분이며 `deploy-production` 동시 실행 그룹을 사용한다.

| 순서 | 구현된 단계 | 확인 목적 |
| --- | --- | --- |
| 1 | 테스트된 브랜치 체크아웃, 실행 커밋 SHA 기록 | 소스와 릴리스 식별자 확보 |
| 2 | SSH 개인 키 설정, 호스트 키 조회 | EC2 연결 가능해야 다음 단계 진행 |
| 3 | `git archive` 업로드, GitHub Secret의 운영 `.env` 전송 | `releases/<SHA 앞 12자리>` 디렉터리에 릴리스 구성 |
| 4 | EC2에서 Compose 빌드·시작·대기 | DB, 마이그레이션, API 2개, 프런트, Caddy의 준비 상태 확인 |
| 5 | 호스트 내부 HTTPS `/api/health` 확인 | 새 릴리스가 정상 응답하는지 확인하고 필요시 이전 릴리스 재기동 |
| 6 | 외부 HTTPS `/api/health` 반복 확인 | 사용자 접근 경로의 응답 확인 |
| 7 | 실패 시 SNS 주제에 알림 시도 | 배포 결과를 운영 채널에 전달 |

**커밋의 파일을 EC2로 보내고 EC2에서 이미지를 빌드**한다. 릴리스 교체는 `current` 심볼릭 링크로 기록되며 최근 3개 릴리스를 보관한다. 각 릴리스의 코드와 배포 경로를 커밋 ID로 추적할 수 있다.

## 5. 실행 결과

| 실행 | 커밋·트리거 | 관측 결과 |
| --- | --- | --- |
| [CI #49964046092](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092) | `8beef50`, `main` push | 정적 검사·테스트·프런트 빌드 성공 |
| [Deploy #49964272282](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964272282) | 같은 커밋의 CI 완료 이벤트 | 자동 배포가 시작됐으나 SSH 설정 단계에서 실패. 서버 배포 결과는 확인되지 않음 |

위 결과는 2026-12-17 GitHub Actions 실행 기록을 기준으로 한다. **CI 품질 게이트는 통과했고, EC2 실제 기동은 배포 실행으로 검증할 단계**다.

## 6. 품질·추적성·보안 설계

- **변경 추적:** CI와 CD 실행은 GitHub 커밋·실행 URL로 연결된다. 서버 릴리스 이름에는 커밋 SHA 앞 12자리를 사용한다. `current` 링크가 현행 릴리스를 가리킨다.
- **배포 전 품질 확인:** `main`의 CI 성공 이벤트를 기준으로 자동 배포 작업을 시작한다.
- **비밀값 취급:** 실제 `.env`는 Git에서 제외한다. 배포 워크플로는 `EC2_SSH_KEY`, `PROD_ENV_FILE`, AWS/SNS 값을 GitHub Secret에서 읽는다.
- **운영 상태 판정:** Compose healthcheck뿐 아니라 Caddy를 통한 내부 HTTPS와 외부 HTTPS를 확인해 앱 프로세스, 프록시, 인증서 경로를 함께 살핀다.
- **운영 알림:** 배포 작업의 실패를 SNS로 전달하는 단계가 구현되어 있다.

## 7. 재현과 확인 방법

```bash
# 저장소 최상위에서 로컬 품질 게이트를 CI와 동일하게 실행
npm ci --prefix frontend
uv sync --project backend --locked
make check
npm run build --prefix frontend

# 운영 Compose 병합 결과 검토(실제 비밀값 출력에 주의)
docker compose --env-file .env -f compose.yaml -f compose.prod.yaml config --quiet
```

실제 배포 결과는 GitHub Actions 실행 기록과 EC2의 HTTPS 응답으로 확인한다. 운영 상태 점검과 재기동 절차는 [배포 및 장애 복구 보고서](DEPLOYMENT_RECOVERY_REPORT.md)에 정리했다.
