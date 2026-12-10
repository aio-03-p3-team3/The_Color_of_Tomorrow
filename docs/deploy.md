---
status: ACTIVE
---

# CI/CD 및 배포 초기 설정

이 문서는 AWS EC2 팀 테스트 환경의 초기 구성과 예정된 CI/CD 흐름을 정리한다. 현재 저장소에는 배포 자동화 워크플로가 없으므로, 아래 절차는 구축 기준이다.

## 배포 환경

팀 테스트는 서울 리전(`ap-northeast-2`)의 Ubuntu 24.04 ARM64 `t4g.medium` 한 대에서 시작한다. Elastic IP를 연결하고 보안 그룹에서는 등록된 팀 IPv4 주소에 TCP 80만 허용한다. 서버 관리는 SSH 키보다 SSM Session Manager를 우선 사용한다. [EC2 T4g](https://aws.amazon.com/ec2/instance-types/t4/) · [AWS 보안 그룹](https://docs.aws.amazon.com/vpc/latest/userguide/vpc_security-groups.html) · [SSM Session Manager](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager.html)

초기 리소스와 역할은 다음 기준으로 준비한다.

- EC2 인스턴스 역할에 SSM 관리, ECR 이미지 pull, Parameter Store `SecureString` 읽기, 백업 S3 업로드 권한을 부여한다.
- GitHub Actions에는 OIDC 역할을 연결한다. 배포 workflow에서 필요한 ECR push, 릴리스 설정 업로드, SSM 명령 실행 권한만 부여한다. 장기 AWS 액세스 키를 GitHub Secret으로 보관하지 않는다. [GitHub Actions의 AWS OIDC](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)
- ECR 저장소는 API와 프런트엔드 이미지별로 만들고, 배포는 태그 대신 이미지 다이제스트를 고정해 수행한다.
- 비공개 S3에는 릴리스별 Compose 설정과 DB 백업을 저장한다. 백업 객체는 암호화하고 14일 후 만료하는 수명 주기를 설정한다.
- 암호화된 gp3 EBS를 루트 디스크 20 GiB, PostgreSQL 데이터 디스크 30 GiB로 분리한다. DB 데이터는 `/srv/app-data/postgres`에 두고 인스턴스 종료 시 보존한다. [EC2 종료 시 볼륨 보존](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/preserving-volumes-on-termination.html)

## EC2 초기 설정

1. Ubuntu 인스턴스에 SSM Agent 연결을 확인하고, 앱 전용 `app-deploy` 계정을 만든다. 운영 명령은 SSM을 통해 실행한다.
2. `app-deploy` 계정에 Rootless Docker와 Docker Compose 플러그인을 설치하고 `loginctl enable-linger app-deploy`를 설정해 로그아웃 후에도 사용자 Docker 서비스가 유지되게 한다. [Rootless Docker 설치](https://docs.docker.com/engine/security/rootless/)
3. EBS 데이터 볼륨을 포맷·마운트하고 `/srv/app-data/postgres` 경로와 소유권을 설정한다. Docker의 Rootless UID/GID 매핑을 고려해 컨테이너가 데이터에 접근할 수 있는지 확인한다.
4. Parameter Store에 모델 API 키, PostgreSQL 관리자 비밀번호, 앱 DB 비밀번호를 `SecureString`으로 저장한다. EC2 초기화 또는 배포 단계에서 인스턴스 역할로 가져와 `/etc/the-color-of-tomorrow/secrets/` 아래에 파일별로 기록하고 권한을 제한한다.
5. `/etc/the-color-of-tomorrow/compose.env`에는 모델명, DB 이름·계정명, 시크릿 파일 경로 등 비밀이 아닌 Compose 치환값을 둔다. 비밀값 자체는 이 파일이나 Git에 저장하지 않는다.
6. 초기 DB에서 `vector` 확장과 일반 권한 앱 계정을 설정한다. 새 DB 생성 시 `deploy/postgres/init/` 스크립트를 적용하고 API의 DB 접속 및 권한을 확인한다.
7. 운영 Compose에서 `frontend`만 `0.0.0.0:8080:8080`으로 호스트에 게시한다. API와 DB는 내부 네트워크에만 둔다. Nginx는 프런트엔드 컨테이너에서 비특권 사용자로 8080 포트를 수신하고, `/api`를 FastAPI에 프록시한다. [Nginx 비특권 이미지](https://github.com/nginx/docker-nginx-unprivileged)

컨테이너 경로는 다음과 같다.

```text
팀 브라우저 → Elastic IP:80 → EC2 iptables → 호스트 TCP 8080
           → Rootless Docker → frontend Nginx:8080 → api:8000 → db:5432
```

Rootless Docker가 비특권 포트 8080을 게시하고 EC2 호스트의 iptables NAT `PREROUTING`에서 외부 TCP 80을 8080으로 리다이렉트한다. 보안 그룹은 TCP 80만 허용해 외부에서 8080으로 직접 접속하지 못하게 한다. [iptables `REDIRECT`](https://man7.org/linux/man-pages/man8/iptables-extensions.8.html#TARGET_EXTENSIONS) · [Rootless Docker 포트 제약](https://docs.docker.com/engine/security/rootless/tips/#exposing-privileged-ports)

아래 예시의 `ens5`는 인바운드 네트워크 인터페이스에 맞게 바꾼다. 부팅 시 규칙이 다시 적용되도록 초기화 서비스에 등록한다.

```sh
ingress_if=ens5
sudo iptables -w -t nat -C PREROUTING -i "$ingress_if" -p tcp \
  --dport 80 -m addrtype --dst-type LOCAL -j REDIRECT --to-ports 8080 ||
  sudo iptables -w -t nat -A PREROUTING -i "$ingress_if" -p tcp \
    --dport 80 -m addrtype --dst-type LOCAL -j REDIRECT --to-ports 8080
```

EC2 내부에서는 `http://127.0.0.1:8080/api/health`, 외부에서는 허용된 팀 IP에서 `http://<Elastic-IP>/api/health`를 요청해 포트 전달과 서비스 상태를 점검한다.

## 환경변수와 시크릿

| 위치 | 내용 |
|---|---|
| 저장소 루트 `.env` | 로컬 개발용 `OPENAI_API_KEY`, 모델명, DB 계정 값. Git에서 제외 |
| `.env.example` | 로컬 변수 이름과 예시 값. 실제 비밀값을 포함하지 않음 |
| EC2 `/etc/the-color-of-tomorrow/compose.env` | 운영 모델명, DB 이름·계정명, 시크릿 파일 경로 |
| AWS Systems Manager Parameter Store | API 키와 DB 비밀번호를 `SecureString`으로 저장 |
| EC2 `/etc/the-color-of-tomorrow/secrets/` | 컨테이너별 시크릿 파일. 읽기 권한을 해당 서비스에 제한 |

Compose의 `--env-file`은 설정 파일의 변수 치환에 사용하고, 컨테이너에는 `environment`와 Compose `secrets`로 필요한 값만 전달한다. 운영 애플리케이션은 `/run/secrets/`에서 시크릿 파일을 읽는다. 프런트엔드 환경변수는 브라우저 번들에 포함될 수 있으므로 `VITE_*`에는 공개 가능한 값만 둔다. [Compose 변수 치환](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/) · [Compose 시크릿](https://docs.docker.com/compose/how-tos/use-secrets/) · [Vite 환경변수](https://vite.dev/guide/env-and-mode)

## CI/CD 흐름

### 지속적 통합

Pull request와 기본 브랜치 업데이트에서 GitHub Actions가 `make check`와 프런트엔드 프로덕션 빌드를 실행한다. 검사에는 Ruff·Biome 린트, 포맷 검사, TypeScript 검사, Vitest가 포함된다. 현재 백엔드 테스트가 준비되면 같은 통합 검사에 추가한다.

### 수동 배포

`main`을 대상으로 수동 배포를 시작하면 다음 순서로 처리한다.

1. GitHub Actions가 OIDC로 AWS 역할을 받아 ARM64 API와 프런트엔드 이미지를 빌드하고 ECR에 푸시한다.
2. 워크플로가 각 이미지의 다이제스트를 기록하고, 해당 커밋의 운영 Compose 설정 및 릴리스 메타데이터를 비공개 S3에 저장한다.
3. 워크플로가 SSM Run Command로 EC2의 `app-deploy` 사용자에게 배포를 요청한다.
4. EC2 배포 과정은 단일 릴리스 잠금을 얻고 EBS 마운트를 확인한 뒤 이미지를 pull한다. DB 준비 및 백업 후 마이그레이션을 적용하고 Compose 서비스를 갱신한다.
5. `/api/health`를 확인하고 성공하면 새 릴리스를 현재 버전으로 기록한다. 실패하면 배포를 실패 처리하고 이전 이미지로 앱을 되돌린다. DB 스키마가 호환되는 범위에서만 애플리케이션 롤백을 수행한다.

## 백업과 복구

PostgreSQL은 EBS에 영속화하고, 일일 덤프와 마이그레이션 직전 덤프를 `pg_dump -Fc`로 만들어 암호화된 S3에 14일 보관한다. 복구 작업은 별도 DB에 백업을 복원한 뒤 초기화 상태, 앱 테이블 소유권, API 접속을 확인한다. 운영 DB에 복원하기 전에는 대상 DB와 백업 시점을 검증한다. [PostgreSQL `pg_dump`](https://www.postgresql.org/docs/17/app-pgdump.html)
