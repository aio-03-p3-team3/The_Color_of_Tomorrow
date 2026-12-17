# 파이프라인 구현 결과 보고서

> **The Color of Tomorrow** · 제출용 구현 보고서 3/3
> 기능 구현 검토 기준: `8beef50` 커밋 · 2026-12-17
> 관련 산출물: [멀티 에이전트 아키텍처 설계서](MULTI_AGENT_ARCHITECTURE.md) · [배포 및 장애 복구 보고서](DEPLOYMENT_RECOVERY_REPORT.md)

## 1. 구현 범위와 결과 판정

저장소에는 **PR·`main` 갱신마다 실행되는 CI**와 **`main`의 CI 성공 후 EC2로 배포를 시도하는 CD**가 구현되어 있다. CI는 프런트·백엔드의 정적 검사, 테스트, 프런트 빌드를 하나의 실패 차단 게이트로 묶는다. CD는 커밋을 릴리스 디렉터리로 전송하고 컨테이너 상태 확인, 롤백, 외부 HTTPS 점검, 실패 알림 단계까지 연결한다.

제출 기준 커밋 `8beef50`의 실제 결과는 **CI 성공 / CD 실패**다. [CI 실행 #49964046092](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092)은 `success`로 끝났다. 그 성공 이벤트로 시작된 [배포 실행 #49964272282](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964272282)는 `Set up SSH` 단계에서 실패했다. 이후 업로드·서버 구동·상태 점검 단계는 `skipped`였다. 따라서 이 보고서의 “구현”은 워크플로와 스크립트가 작성되어 있다는 뜻이며, 운영 배포 완료를 뜻하지 않는다.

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

CI와 CD 정의는 각각 [`.github/workflows/ci.yaml`](.github/workflows/ci.yaml), [`.github/workflows/deploy.yaml`](.github/workflows/deploy.yaml)이다. 서버에서 실행되는 배포 로직은 [`deploy/ec2/deploy.sh`](deploy/ec2/deploy.sh), 서비스 토폴로지는 [`compose.prod.yaml`](compose.prod.yaml)에 있다. 별도 ECR 이미지 배포, OIDC, SSM, S3 아티팩트 저장은 현재 워크플로에 구현되어 있지 않다.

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

백엔드 테스트에는 장면 그래프, 대사 블록, 가드레일, 생성 게임 API, 저장·복원, 시나리오와 UI 계약을 확인하는 파일이 포함된다. 프런트엔드에는 게임 화면, 입력, 저장 목록, 운영 화면 등을 검사하는 Vitest 테스트가 있다. 이 분류는 저장소의 테스트 파일과 `Makefile`에서 확인한 것이다. **실제 외부 모델의 서사 품질과 EC2 구동**은 이 CI만으로 검증되지 않는다.

## 4. CD 파이프라인 상세

배포 워크플로는 `workflow_run`으로 `main`의 CI 완료를 받고, 결론이 `success`일 때 배포 작업을 실행한다. 운영자는 `workflow_dispatch`로도 시작할 수 있다. 작업 제한 시간은 30분이며 `deploy-production` 동시 실행 그룹을 사용한다.

| 순서 | 구현된 단계 | 성공 기준 또는 실패 처리 |
| --- | --- | --- |
| 1 | 테스트된 브랜치 체크아웃, 실행 커밋 SHA 기록 | 소스와 릴리스 식별자 확보 |
| 2 | SSH 개인 키 설정, 호스트 키 조회 | EC2 연결 가능해야 다음 단계 진행 |
| 3 | `git archive` 업로드, GitHub Secret의 운영 `.env` 전송 | `releases/<SHA 앞 12자리>` 디렉터리에 릴리스 구성 |
| 4 | EC2에서 Compose 빌드·시작·대기 | DB, 마이그레이션, API 2개, 프런트, Caddy의 준비 상태 확인 |
| 5 | 호스트 내부 HTTPS `/api/health` 확인 | 실패 시 이전 릴리스 재기동 시도 |
| 6 | 외부 HTTPS `/api/health` 반복 확인 | 실패하면 작업 실패. 현재 이 단계에서 자동 롤백하지 않음 |
| 7 | 실패 시 SNS 주제에 알림 시도 | `SNS_TOPIC_ARN`이 비어 있으면 알림을 건너뛰고 단계는 성공 처리 |

이미지는 러너에서 빌드해 레지스트리에 저장하는 방식이 아니다. **커밋의 파일을 EC2로 보내고 EC2에서 이미지를 빌드**한다. 릴리스 교체는 `current` 심볼릭 링크로 기록되며 최근 3개 릴리스만 남긴다. 이 방식은 설정이 단순하지만 EC2의 빌드 시간과 네트워크 상태에 배포 시간이 의존한다.

## 5. 최신 실행의 단계별 증거

| 실행 | 커밋·트리거 | 관측 결과 | 확인 가능한 결론 |
| --- | --- | --- | --- |
| [CI #49964046092](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092) | `8beef50`, `main` push | `success` | 코드 검사·테스트·프런트 빌드 워크플로 통과 |
| [Deploy #49964272282](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964272282) | 같은 커밋의 CI 완료 이벤트 | `failure`, `Set up SSH` 실패 | 서버 연결 준비에서 중단 |
| 같은 배포의 후속 단계 | 릴리스 업로드, EC2 빌드·기동, 외부 healthcheck | 모두 `skipped` | 새 버전의 운영 배포·서비스 정상 동작은 미확인 |
| 같은 배포의 알림 단계 | `Alert by e-mail (SNS)` | 단계 `success` | 알림 단계는 실행됐으나 SNS 발송·수신 여부는 별도 확인 필요 |

위 실행 기록은 2026-12-17에 GitHub Actions의 워크플로·작업 단계 결과를 조회해 정리했다. 성공한 CI에 실패한 CD를 섞어 하나의 “전체 파이프라인 성공”으로 표기하지 않는다. 추가로 팀 저장소의 `39e9e13` 커밋도 [CI 성공](https://github.com/aio-03-p3-team3/The_Color_of_Tomorrow/actions/runs/49958825928) 뒤 [배포 SSH 설정 실패](https://github.com/aio-03-p3-team3/The_Color_of_Tomorrow/actions/runs/49959035634)로 끝나, 최신 실패가 검사 단계와는 구별됨을 확인했다.

## 6. 품질·추적성·보안 설계

- **변경 추적:** CI와 CD 실행은 GitHub 커밋·실행 URL로 연결된다. 서버 릴리스 이름에는 커밋 SHA 앞 12자리를 사용한다. `current` 링크가 현행 릴리스를 가리킨다.
- **배포 전 차단:** PR의 린트·포맷·타입·테스트·빌드 실패는 성공한 `main` CI 이벤트가 아니므로 자동 배포 작업으로 이어지지 않는다.
- **비밀값 취급:** 실제 `.env`는 Git에서 제외한다. 배포 워크플로는 `EC2_SSH_KEY`, `PROD_ENV_FILE`, AWS/SNS 값을 Secret에서 읽는다. Secret을 설정하지 않았거나 서버가 접근 불가하면 배포가 실패할 수 있다. 이 보고서는 어떤 비밀값도 기록하지 않는다.
- **운영 상태 판정:** Compose healthcheck뿐 아니라 Caddy를 통한 내부 HTTPS와 외부 HTTPS를 확인해 앱 프로세스, 프록시, 인증서 경로를 함께 살핀다.
- **오류 알림:** 실패 시 SNS 게시 단계가 구현되어 있다. `SNS_TOPIC_ARN`이 없는 경우에는 게시하지 않도록 작성되어 있으므로 작업 단계 성공만으로 메일 도착을 입증할 수 없다.

## 7. 현재 한계와 다음 검증 기준

1. **SSH 실패 해소:** GitHub Secret과 서버 호스트, 사용자, 방화벽/접근 경로를 점검한 뒤 같은 저장소에서 새 배포 실행이 업로드·내부·외부 상태 확인까지 완료되어야 CD 성공을 주장할 수 있다.
2. **테스트된 SHA와 배포 SHA 일치:** 현재 `workflow_run.head_branch`를 체크아웃한 뒤 그 시점의 HEAD를 배포한다. CI 완료와 배포 시작 사이에 브랜치가 움직이면 다른 커밋이 배포될 수 있다. 정확한 `head_sha`를 안전하게 가져오고 일치 여부를 검사해야 한다.
3. **수동 배포의 검사 게이트:** `workflow_dispatch`는 현재 CI 성공 여부를 확인하지 않는다. 수동 경로에도 대상 커밋의 검사 결과 확인이 필요하다.
4. **배포 후 실패 롤백:** 외부 healthcheck에서만 실패하면 이전 릴리스 재기동이 자동으로 실행되지 않는다. 외부 점검까지 릴리스 승인 조건으로 묶어야 한다.
5. **데이터 복구:** 현재 파이프라인에는 DB 외부 백업·복원 시험이 없다. 앱 코드 롤백과 데이터 복구를 구분해 별도 절차와 증거를 마련해야 한다.

## 8. 재현과 확인 방법

```bash
# 저장소 최상위에서 로컬 품질 게이트를 CI와 동일하게 실행
npm ci --prefix frontend
uv sync --project backend --locked
make check
npm run build --prefix frontend

# 운영 Compose 병합 결과 검토(실제 비밀값 출력에 주의)
docker compose --env-file .env -f compose.yaml -f compose.prod.yaml config --quiet
```

실제 배포 판정은 로컬 명령이 아니라 해당 저장소의 GitHub Actions 실행과 EC2의 HTTPS 응답을 기준으로 한다. 배포 실패 시 먼저 Actions의 **첫 실패 단계**를 확인하고, 서버에 도달한 뒤에는 [배포 및 장애 복구 보고서](DEPLOYMENT_RECOVERY_REPORT.md)의 점검 순서를 따른다.
