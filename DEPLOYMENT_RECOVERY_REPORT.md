# 배포 및 장애 복구 보고서

> **The Color of Tomorrow** · 제출용 운영 보고서 2/3
> 기능 구현 검토 기준: `8beef50` 커밋 · 2026-12-17
> 관련 산출물: [멀티 에이전트 아키텍처 설계서](MULTI_AGENT_ARCHITECTURE.md) · [파이프라인 구현 결과 보고서](PIPELINE_IMPLEMENTATION_REPORT.md)

## 1. 운영 설계 요약

저장소에는 HTTPS 진입점, 정적 프런트엔드, 두 API 인스턴스, PostgreSQL, 상태 확인, 컨테이너 자동 재시작, 이전 릴리스 재기동 절차가 구현되어 있다. 배포는 CI 통과 후 시작하며, 서버 내부와 외부에서 HTTPS 상태를 확인하도록 구성했다. 이 보고서는 **배포 구성·장애 대응 구현과 자동 테스트 근거**를 중심으로 정리한다. GitHub Actions의 실제 실행 결과는 [파이프라인 구현 결과 보고서](PIPELINE_IMPLEMENTATION_REPORT.md#5-실행-결과)에 기록했다.

## 2. 운영 배포 구조

```mermaid
flowchart LR
    P[브라우저] -->|HTTPS 443| C[Caddy: 인증서·TLS]
    C --> F[Nginx: 정적 화면·API 프록시]
    F -->|IP 해시 / 장애 우회| A1[FastAPI api]
    F -->|IP 해시 / 장애 우회| A2[FastAPI api2]
    A1 --> DB[(PostgreSQL + pgvector)]
    A2 --> DB
    H[autoheal] -->|unhealthy 재시작| F
    H --> A1
    H --> A2
    H --> C
```

| 구성 요소 | 현재 구현 | 장애 감지·복구 방식 |
| --- | --- | --- |
| Caddy | 공개 포트 80/443, 도메인 인증서 자동 발급·갱신, HTTPS 프록시 | 관리 API 상태 검사, `restart: unless-stopped`, `autoheal` 라벨 |
| Nginx 프런트엔드 | 빌드된 React 화면 제공, `/api/`를 두 API에 전달 | `/healthz` 검사, 실패한 업스트림 재시도, 동적 Docker DNS 재해석 |
| `api` / `api2` | 같은 FastAPI 이미지 2개, 영속 상태는 공유 DB | `/api/health` 검사. 첫 API가 healthy된 뒤 두 번째 API 시작 |
| `migrate` | API 이미지로 Alembic `upgrade head`를 먼저 실행 | DB가 healthy일 때 실행, 성공해야 API 시작 |
| PostgreSQL | `pgvector/pgvector:pg17`, `postgres_data` 이름 붙은 볼륨 | `pg_isready`, 컨테이너 종료 시 재시작, 볼륨에 데이터 보존 |
| `autoheal` | 10초 주기로 라벨이 있는 unhealthy 컨테이너 감시 | Docker 소켓을 통해 대상 컨테이너 재시작 |

Compose 설정은 [`compose.yaml`](compose.yaml)과 [`compose.prod.yaml`](compose.prod.yaml)을 합쳐 사용한다. 공개 진입점은 Caddy이며 프런트엔드·API·DB는 Compose 내부 네트워크로 연결한다. Nginx는 클라이언트 IP를 기준으로 API를 선택해 프로세스 메모리에 있는 선행 생성 결과를 재활용하기 쉽게 하고, 502/503/504 또는 연결 오류가 나면 다른 API로 재시도한다.

## 3. 배포 절차와 전환 기준

[`deploy.yaml`](.github/workflows/deploy.yaml)은 `main`의 CI 완료 이벤트가 성공일 때 또는 수동 실행일 때 시작한다. 러너는 저장소를 체크아웃하고 SSH 키·호스트를 설정한 후, 해당 커밋의 `git archive`를 EC2의 `~/color-of-tomorrow/releases/<커밋 앞 12자리>/`에 전송한다. 운영 환경 파일은 GitHub Secret `PROD_ENV_FILE`에서 받아 EC2의 `~/color-of-tomorrow/.env`에 제한된 권한으로 쓴다. 저장소의 로컬 `.env`는 Git에서 제외되어 있다.

EC2의 [`deploy.sh`](deploy/ec2/deploy.sh)는 다음을 수행한다.

1. `current` 심볼릭 링크가 가리키는 직전 릴리스를 기억한다.
2. 새 릴리스 디렉터리에서 `docker compose ... up -d --build --remove-orphans --wait`를 실행한다. DB 상태 확인과 마이그레이션, API·프런트엔드·Caddy의 healthcheck가 Compose 시작 조건이다.
3. 호스트 내부에서 Caddy를 경유한 `https://<도메인>/api/health` 요청을 추가 확인한다. 인증서 검증을 끄지 않고 `--resolve`로 로컬 주소를 지정한다.
4. 성공하면 `current`를 새 릴리스로 바꾸고 최근 세 개의 릴리스를 남긴다. 실패하면 상태·최근 로그를 출력한 뒤 이전 릴리스의 Compose 구성을 다시 올리고 상태를 확인한다.
5. 러너에서도 외부 `https://<도메인>/api/health`를 반복 확인한다. 배포 워크플로가 실패하면 설정된 SNS 주제로 실패 알림을 시도한다.

### 이전 릴리스 재기동

EC2에서 새 릴리스의 `compose up`이나 **서버 내부** HTTPS 상태 확인이 통과하지 않으면 [`deploy.sh`](deploy/ec2/deploy.sh)가 직전 릴리스의 Compose 구성을 다시 올리고 상태를 확인한다. GitHub Actions의 **외부** HTTPS 확인은 별도 단계로 배치되어 배포 결과와 알림에 반영된다. 이 재기동 절차는 애플리케이션 릴리스를 대상으로 하며 DB 마이그레이션은 별도로 관리한다.

## 4. 장애 복구의 다층 구조

| 장애 계층 | 탐지 | 자동 대응 |
| --- | --- | --- |
| 모델 호출 일시 장애 | 시간 초과, 연결 오류, 429, 서버 오류 | 호출별 최대 2회 추가 재시도. 기본 간격 0.5초·1초 |
| 생성 장면 지연 | 플레이어가 기다리는 단계가 기본 30초를 넘김 | 긴급 호출 막간극으로 이야기 흐름을 이어 주고 다음 위치에서 다시 시도 |
| 막간극 이후 재시도 | 다음 장면도 준비되지 않음 | `503 SCENE_DELAYED`와 `escalated` 이벤트로 운영자 확인 지점을 명시 |
| 기억 검색 예외 | 임베딩·벡터 조회 오류 | 최근 관찰을 활용해 대화 진행 |
| 유휴 DB 연결 단절 | SQLAlchemy `pool_pre_ping`, 체크포인트 풀의 연결 검사 | 사용 전 연결을 확인해 새 연결 사용 |
| API 인스턴스 상태 저하 | API healthcheck, Nginx 업스트림 오류 | 다른 API로 요청을 전달하고 autoheal이 컨테이너 재시작 |
| 배포 중 서비스 상태 저하 | Compose `--wait`와 서버 내부 HTTPS 검사 | 직전 릴리스 Compose 구성 재기동 |
| 프로세스 재시작 | 시작·종료 이벤트 기록 | 저장된 세션의 이어하기 상태 기록 |

LLM 호출의 기본 제한은 대사·반응 8초, 장면 계획·초안 15초이며 `OPENAI_RETRIES=2`다. 이 값은 [`settings.py`](backend/app/settings.py)의 기본값이고 운영 환경변수로 조정 가능하다. 장면 대기 기본값은 30초다. 복구 로그는 호출 재시도 성공(`recovered`), 막간극(`interlude`), 운영자 확인(`escalated`)을 구분해 저장한다. 운영 화면은 전체 복구 비율과 재시도로 회복된 비율을 함께 보여 준다.

## 5. 상태 보존과 관측

플레이어가 확인한 진행은 세션 트랜잭션으로 DB에 저장한다. 생성 장면의 작업 영수증과 체크포인트는 중복 요청 또는 재시작 후 같은 장면을 처리하는 데 쓰인다. PostgreSQL 데이터는 Compose 이름 붙은 볼륨에 남으며, API 컨테이너 재생성만으로 삭제되지 않는다. 서버 시작·정상 종료·비정상 종료 추정·재시작 후 이어하기는 `recovery_events`에 기록된다. 복구와 가드레일 이벤트는 [`/api/ops/summary`](backend/app/api/ops.py)에서 별도로 확인할 수 있다.

## 6. 구현과 테스트 근거

| 검증 대상 | 근거 | 확인 내용 |
| --- | --- | --- |
| 모델 호출 복구 | [`test_agent_model.py`](backend/tests/test_agent_model.py) | 시간 초과 후 재시도 성공과 재시도 소진 |
| 이야기 대체·재개 | [`test_generated_game_api.py`](backend/tests/test_generated_game_api.py) | 막간극 표시와 재개, 장면 대기 제한, `SCENE_DELAYED` 응답 |
| 저장 후 재시작 | [`test_lifecycle.py`](backend/tests/test_lifecycle.py) | 시작·종료 기록, 저장된 세션 재개 집계 |
| 통합 검사 | [GitHub Actions CI 실행](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092) | 제출 기준 커밋의 검사 워크플로 성공 |

이 표는 자동 테스트와 코드에서 확인한 범위다. 서버 연결 이후의 배포 실행 결과는 [파이프라인 보고서](PIPELINE_IMPLEMENTATION_REPORT.md#5-실행-결과)에 구분해 기록했다.

## 7. 운영자가 실행할 점검·복구 절차

1. GitHub Actions 실행에서 배포 단계와 서버 연결 상태를 확인한다. 연결 설정에는 `EC2_HOST`, `EC2_USER`, `EC2_SSH_KEY` Secret을 사용한다.
2. 서버에서는 `docker compose -p color-prod --env-file ~/color-of-tomorrow/.env -f compose.yaml -f compose.prod.yaml ps`로 서비스 상태를, 같은 옵션의 `logs --tail 100`으로 동작 기록을 본다. 명령은 해당 릴리스 디렉터리에서 실행한다.
3. `https://<운영 도메인>/api/health`와 화면의 기본 경로를 확인한다. 두 API 중 하나만 실패하면 Nginx의 업스트림과 autoheal 재시작을 확인한다.
4. 배포 직후 상태가 나쁘면 `current`가 가리키는 이전 릴리스와 배포 로그를 확인한다. DB 스키마 호환성을 확인한 뒤에만 이전 앱 버전으로 되돌린다.
5. 플레이어 장면 지연은 운영 화면의 `llm_timeout`, `scene_timeout`, `interlude`, `escalated`를 구분해 본다. `escalated`가 반복되면 모델 설정·공급자 상태·DB 연결을 조사한다.
