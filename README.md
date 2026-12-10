# The Color of Tomorrow

`The Color of Tomorrow`는 가상의 스마트폰을 통해 AI 캐릭터와 대화하고 관계를 만들어 가는 싱글 플레이 연애 시뮬레이션·대화형 어드벤처입니다. 플레이어의 대화와 선택, 약속, 사건 참여가 캐릭터의 기억과 관계의 흐름에 반영되며, 12월 25일의 마지막 에피소드로 이어집니다.

## 프로젝트 개요

- **플랫폼:** 모바일 화면비 기반 웹 게임
- **주요 인터페이스:** 메신저, 데이트 도우미, 캘린더, SNS 등을 담은 가상 스마트폰
- **구성:** React · TypeScript 프런트엔드, Python · FastAPI 백엔드, PostgreSQL 데이터베이스
- **개발 실행:** Docker Compose
- **CI/CD** Github Actions, AWS EC2,ECR

## 문서 상태 코드

문서 파일 맨 위의 `status` 값은 해당 문서의 사용 상태를 나타냅니다.
`NEEDS_UPDATE` 문서에는 `reason` 항목으로 업데이트 사유를 기록합니다.

| 상태 코드 | 의미 |
|---|---|
| `ACTIVE` | 현재 프로젝트의 진행 방향과 일치하는 문서입니다. 구현이 진행 중이거나 미구현 항목이 있어도 이 방향과 일치하면 `ACTIVE`입니다. |
| `INACTIVE` | 사용하면 안 되는 문서입니다. |
| `NEEDS_UPDATE` | 내용이 현재 프로젝트와 동기화되지 않아 업데이트가 필요합니다. |
| `OUT_OF_DATE` | 현재 소스와 일치하지 않는 오래된 문서입니다. 최신 기준으로 사용하면 안 되며 업데이트가 필요합니다. |

## 주요 문서

| 문서 | 설명 |
|---|---|
| [개발 문서](docs/DEVELOPMENT.md) | 기술 스택, 저장소 구조, 로컬 개발과 검사 방법, /Makefile 사용법 |
| [게임 시스템 기획서](docs/01_Game_System_Design.md) | 게임 콘셉트, 주요 기능, 플레이 흐름과 규칙 |
| [동적 시나리오 시스템](docs/01-1_Scenario_System_Design.md) | 시나리오 생성, 캐릭터 일과와 사건 구성 |
| [캐릭터 상태 설계](docs/04_Character_State_Design.md) | 캐릭터 상태와 관계·기억 설계 |
| [데이터베이스 스키마](docs/05_Database_Schema.md) | 데이터 모델과 저장 규칙 |
| [배포 문서](docs/deploy.md) | 배포 환경과 배포 절차 |
| [화면 설계서 인덱스](docs/frontend/screen_design/) | 스마트폰 화면별 UI와 동작 명세 |

## 로컬 개발

Docker Compose 기반 개발 환경과 필요한 환경 변수는 [개발 문서](docs/DEVELOPMENT.md)를 참고하세요. 환경 변수 예시는 [`.env.example`](.env.example)에 있습니다.
