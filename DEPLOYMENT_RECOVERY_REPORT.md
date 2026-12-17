# 배포 및 장애 복구 보고서

> **The Color of Tomorrow** · 제출용 운영 보고서 2/3
> 기능 구현 검토 기준: `8beef50` 커밋 · 2026-12-17
> 관련 산출물: [멀티 에이전트 아키텍처 설계서](MULTI_AGENT_ARCHITECTURE.md) · [파이프라인 구현 결과 보고서](PIPELINE_IMPLEMENTATION_REPORT.md)

## 1. 현재 상태 요약

저장소에는 HTTPS 진입점, 정적 프런트엔드, 두 API 인스턴스, PostgreSQL, 상태 확인, 컨테이너 자동 재시작, 실패 시 이전 릴리스로 되돌리는 스크립트가 구현되어 있다. **코드에 배포·복구 경로가 존재한다는 것과 EC2에서 배포가 성공했다는 것은 다르다.** 제출 기준 최신 커밋의 [CI 실행](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092)은 성공했지만, [자동 배포 실행](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964272282)은 `Set up SSH` 단계에서 실패했다. 그 실행에서는 릴리스 업로드·컨테이너 교체·외부 상태 점검이 실행되지 않았다. 따라서 아래의 EC2 토폴로지와 롤백은 **구현된 절차**이며, 실제 운영 성공과 복구 시간은 아직 측정 결과로 주장하지 않는다.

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
| PostgreSQL | `pgvector/pgvector:pg17`, `postgres_data` 이름 붙은 볼륨 | `pg_isready`, 컨테이너 종료 시 재시작. 동일 호스트 장애에는 별도 복제 없음 |
| `autoheal` | 10초 주기로 라벨이 있는 unhealthy 컨테이너 감시 | Docker 소켓을 통해 재시작. 자기 자신이나 DB에는 라벨 없음 |

Compose 설정은 [`compose.yaml`](compose.yaml)과 [`compose.prod.yaml`](compose.prod.yaml)을 합쳐 사용한다. 공개 진입점은 Caddy이며 프런트엔드·API·DB는 Compose 내부 네트워크로 연결한다. Nginx는 클라이언트 IP를 기준으로 API를 선택해 프로세스 메모리에 있는 선행 생성 결과를 재활용하기 쉽게 하고, 502/503/504 또는 연결 오류가 나면 다른 API로 재시도한다. 이 구성은 API 한 인스턴스 고장에는 대응하지만 DB와 EC2 자체는 단일 장애 지점이다.

## 3. 배포 절차와 전환 기준

[`deploy.yaml`](.github/workflows/deploy.yaml)은 `main`의 CI 완료 이벤트가 성공일 때 또는 수동 실행일 때 시작한다. 러너는 저장소를 체크아웃하고 SSH 키·호스트를 설정한 후, 해당 커밋의 `git archive`를 EC2의 `~/color-of-tomorrow/releases/<커밋 앞 12자리>/`에 전송한다. 운영 환경 파일은 GitHub Secret `PROD_ENV_FILE`에서 받아 EC2의 `~/color-of-tomorrow/.env`에 제한된 권한으로 쓴다. 저장소의 로컬 `.env`는 Git에서 제외되어 있다.

EC2의 [`deploy.sh`](deploy/ec2/deploy.sh)는 다음을 수행한다.

1. `current` 심볼릭 링크가 가리키는 직전 릴리스를 기억한다.
2. 새 릴리스 디렉터리에서 `docker compose ... up -d --build --remove-orphans --wait`를 실행한다. DB 상태 확인과 마이그레이션, API·프런트엔드·Caddy의 healthcheck가 Compose 시작 조건이다.
3. 호스트 내부에서 Caddy를 경유한 `https://<도메인>/api/health` 요청을 추가 확인한다. 인증서 검증을 끄지 않고 `--resolve`로 로컬 주소를 지정한다.
4. 성공하면 `current`를 새 릴리스로 바꾸고 최근 세 개의 릴리스를 남긴다. 실패하면 상태·최근 로그를 출력한 뒤 이전 릴리스의 Compose 구성을 다시 올리고 상태를 확인한다.
5. 러너에서도 외부 `https://<도메인>/api/health`를 반복 확인한다. 배포 워크플로가 실패하면 설정된 SNS 주제로 실패 알림을 시도한다.

### 자동 롤백이 작동하는 범위

| 실패 지점 | 현재 동작 |
| --- | --- |
| EC2에서 새 릴리스의 `compose up` 또는 **서버 내부** HTTPS 상태 확인 실패 | [`deploy.sh`](deploy/ec2/deploy.sh)가 이전 릴리스의 컨테이너를 다시 올리고 상태를 확인한다. |
| GitHub Actions 러너의 **외부** HTTPS 상태 확인만 실패 | 워크플로를 실패로 기록하고 알림 단계를 실행한다. 현재 워크플로에는 이 시점의 자동 롤백 명령이 없다. |
| 새 릴리스에서 DB 마이그레이션이 적용된 뒤 앱을 이전 릴리스로 돌리는 경우 | 배포 스크립트는 Alembic `downgrade`를 자동 실행하지 않는다. 이전 앱이 새 DB 스키마와 호환되는지 확인해야 한다. |

즉, 자동 롤백은 **EC2 내부 배포 검사 실패에 대한 애플리케이션 복구 절차**다. 외부 접근 실패와 DB 스키마 복구까지 완료했다는 뜻은 아니다. Alembic 마이그레이션 파일에는 `downgrade()`가 있지만 현재 배포 경로에서 호출하지 않는다.

## 4. 장애 복구의 다층 구조

| 장애 계층 | 탐지 | 자동 대응 | 남는 한계 |
| --- | --- | --- | --- |
| 모델 호출 일시 장애 | 시간 초과, 연결 오류, 429, 서버 오류 | 호출별 최대 2회 추가 재시도. 기본 간격 0.5초·1초 | 잘못된 자격 증명이나 장기 장애는 재시도로 해결되지 않음 |
| 생성 장면 지연 | 플레이어가 기다리는 단계가 기본 30초를 넘김 | 준비된 긴급 호출 막간극을 보여 주고 뒤의 이야기 위치에서 다시 시도 | 대체 장면은 원래 대사를 복원한 것이 아니라 진행을 위한 폴백 |
| 막간극 이후 재실패 | 다음 장면도 준비되지 않음 | `503 SCENE_DELAYED`, 복구 이벤트에 `escalated` 기록 | 운영자 확인과 장애 원인 해결이 필요 |
| 기억 검색 실패 | 임베딩·벡터 조회 예외 | 해당 검색 결과 없이 최근 관찰을 활용해 진행 | 오래된 기억의 반영은 일시적으로 약해질 수 있음 |
| DB 연결 단절 | SQLAlchemy `pool_pre_ping`, 체크포인트 풀의 연결 검사 | 끊긴 유휴 연결 교체 | DB 전체 중단에는 적용되지 않음 |
| API 한 인스턴스 실패 | API healthcheck, Nginx 업스트림 오류 | Nginx가 다른 API로 우회, autoheal이 unhealthy 컨테이너 재시작 | 두 API 모두 실패하거나 DB가 중단되면 서비스 불가 |
| 배포 중 서비스 불건전 | Compose `--wait`와 호스트 내부 HTTPS 검사 | 직전 릴리스 Compose 구성 재기동 | DB 마이그레이션 역복구는 하지 않음 |
| 비정상 프로세스 종료 | 시작 기록 이전에 정상 종료 기록이 없는지 확인 | 재시작 후 저장된 세션 재개 가능성 기록 | 종료 직전 미확정 작업은 플레이어가 다시 요청해야 함 |

LLM 호출의 기본 제한은 대사·반응 8초, 장면 계획·초안 15초이며 `OPENAI_RETRIES=2`다. 이 값은 [`settings.py`](backend/app/settings.py)의 기본값이고 운영 환경변수로 조정 가능하다. 장면 대기 기본값은 30초다. 복구 로그는 호출 재시도 성공(`recovered`), 막간극(`interlude`), 사람 확인 필요(`escalated`)를 구분해 저장한다. 운영 화면의 성공 비율은 재시도 성공과 막간극을 합산한 비율이며, 재시도만의 비율도 따로 보여 준다. 막간극은 원래 생성 결과를 회복한 것과 같지 않으므로 수치를 해석할 때 이 차이를 유지한다.

## 5. 상태 보존과 관측

플레이어가 확인한 진행은 세션 트랜잭션으로 DB에 저장한다. 생성 장면의 작업 영수증과 체크포인트는 중복 요청 또는 재시작 후 같은 장면을 처리하는 데 쓰인다. PostgreSQL 데이터는 Compose 이름 붙은 볼륨에 남으며, API 컨테이너 재생성만으로 삭제되지 않는다. 서버 시작·정상 종료·비정상 종료 추정·재시작 후 이어하기는 `recovery_events`에 기록된다. 복구와 가드레일 이벤트는 [`/api/ops/summary`](backend/app/api/ops.py)에서 별도로 확인할 수 있다.

**백업·재해 복구 상태:** 저장소에는 PostgreSQL 볼륨을 외부 저장소로 백업하거나 복원 검증하는 자동화가 없다. 단일 EC2 또는 볼륨 손실을 복구할 RPO·RTO를 입증할 수 없다. `docs/deploy.md`의 S3·EBS·SSM 관련 내용은 초기 계획 문서이고 현재 배포 워크플로의 구현 상태로 간주하지 않는다.

## 6. 제출 기준 실행 증거와 판정

| 검증 항목 | 관측 결과 | 판정 |
| --- | --- | --- |
| 최신 커밋 CI | [GitHub Actions CI 실행](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964046092) 성공 | 검사 파이프라인 통과 |
| 최신 커밋 배포 | [GitHub Actions 배포 실행](https://github.com/encore-ai-campus/aio-03-p3-2team/actions/runs/49964272282) 실패 | `Set up SSH` 실패. 업로드·배포·외부 점검 미실행 |
| 배포 실패 알림 단계 | 같은 배포 실행의 `Alert by e-mail (SNS)` 단계 성공 | 단계가 실행된 사실만 확인. 실제 메일 수신은 미확인 |
| 컨테이너 자가 복구 | Compose 라벨·healthcheck·autoheal 설정 존재 | EC2에서 장애 주입 후 회복 시간 측정은 미확인 |
| 이전 릴리스 롤백 | `deploy.sh`에 실패 분기와 재기동 구현 | 최신 실행은 SSH 단계에서 멈춰 롤백 분기 미실행 |

코드 수준의 장애 경로는 자동 테스트도 포함한다. [`test_agent_model.py`](backend/tests/test_agent_model.py)는 모델 호출의 시간 초과 후 재시도 성공과 재시도 소진을, [`test_generated_game_api.py`](backend/tests/test_generated_game_api.py)는 생성 실패 후 막간극·재개, 재실패 시 `SCENE_DELAYED`, 장면 대기 제한을 검증한다. [`test_lifecycle.py`](backend/tests/test_lifecycle.py)는 정상/비정상 종료 기록과 저장된 세션의 재개 집계를 검증한다. 이들은 외부 모델·EC2에 장애를 주입한 운영 시험과는 별개다.

이 판정은 **구현 여부**, **CI 검증**, **운영 실행 결과**를 분리한다. CI 성공을 운영 배포 성공으로 표현하지 않는다.

## 7. 운영자가 실행할 점검·복구 절차

1. GitHub Actions 배포 실행에서 첫 실패 단계를 확인한다. 현재는 `Set up SSH`이므로 `EC2_HOST`, `EC2_USER`, `EC2_SSH_KEY` Secret의 설정 여부와 EC2 접근 경로를 점검해야 한다. 비밀값은 로그나 이슈에 붙여 넣지 않는다.
2. SSH가 통과한 이후에는 `docker compose -p color-prod --env-file ~/color-of-tomorrow/.env -f compose.yaml -f compose.prod.yaml ps`로 서비스 상태를, 같은 옵션의 `logs --tail 100`으로 오류를 본다. 명령은 해당 릴리스 디렉터리에서 실행한다.
3. `https://<운영 도메인>/api/health`와 화면의 기본 경로를 확인한다. 두 API 중 하나만 실패하면 Nginx의 업스트림과 autoheal 재시작을 확인한다.
4. 배포 직후 상태가 나쁘면 `current`가 가리키는 이전 릴리스와 배포 로그를 확인한다. DB 스키마 호환성을 확인한 뒤에만 이전 앱 버전으로 되돌린다.
5. 플레이어 장면 지연은 운영 화면의 `llm_timeout`, `scene_timeout`, `interlude`, `escalated`를 구분해 본다. `escalated`가 반복되면 모델 설정·공급자 상태·DB 연결을 조사한다.

## 8. 우선 보완 과제

1. **배포 연결 완성:** SSH Secret과 서버 접근 구성을 확인하고 새 배포 실행에서 업로드, 내부·외부 healthcheck까지 통과한 증거를 남긴다.
2. **검증된 버전 고정:** 현재 배포 워크플로는 CI가 검사한 정확한 SHA 대신 브랜치 이름으로 체크아웃한다. 새 커밋이 중간에 들어오면 검사한 버전과 배포 버전이 달라질 수 있으므로 SHA 일치 검사를 추가한다.
3. **DB 백업·복원 연습:** 볼륨 외부 백업과 별도 DB 복원 검증을 마련하고 복구 목표 시간을 실제 시험으로 측정한다.
4. **롤백 범위 확대:** 외부 healthcheck 실패에도 명시적으로 이전 버전으로 되돌리고, 마이그레이션의 하위 호환 조건을 릴리스 절차에 포함한다.
5. **보안·운영 경계:** `autoheal`의 Docker 소켓 접근과 `ssh-keyscan` 기반 호스트 등록을 검토해 배포 권한과 호스트 검증 방식을 강화한다.
