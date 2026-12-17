# 황태자 전하의 고백공격은 자동 재시도 됩니다

**His Highness the Crown Prince’s Confession Attack Will Automatically Retry**

황태자와 세 명의 히로인이 등장하는 LLM 적용 2D 비주얼 노벨입니다. PC용 전형적인 비주얼 노벨 구성을 목표로 합니다.

## 화면 방향

- **플랫폼:** 데스크톱 웹
- **화면 구성:** 배경과 캐릭터 스탠딩 일러스트, 대사·내레이션 창, 선택지
- **연출:** 장면 전환, 캐릭터 표정 변화, 선택에 따른 대화와 이야기 진행

## 현재 구현 상태

현재 프런트엔드는 React, TypeScript, Vite로 시작 화면과 프롤로그 첫 대화 12줄을 표시합니다. 시작 화면은 [레이아웃 참고 이미지](docs/design-references/title-screen-layout-reference.png)를 HTML·CSS로 재현했고, `처음부터` 메뉴는 대화 화면으로 이동합니다. 계정, 선택지, 이어하기와 저장 UI는 아직 게임 API에 연결되지 않았습니다.

백엔드는 이메일 가입·로그인, 계정별 이어하기, 수동 스냅샷 저장·복원을 지원합니다. 게시된 프롤로그에서 데이트 상대를 선택하고 크리스마스의 고백과 엔딩까지 진행할 수 있습니다. 실행 방법과 API 계약은 [개발 가이드](docs/DEVELOPMENT.md#게임-api)를 참고하세요.

## 주요 문서

| 문서 | 내용 |
|---|---|
| [제품 요구사항](docs/PRD.md) | 게임 개요, 현재 구현 상태, 핵심 플레이와 기능 요구사항 |
| [화면 디자인 가이드](DESIGN.md) | 게임 UI의 시각 방향, 화면 구성과 디자인 기준 |
| [디자인 개발 시스템](docs/DESIGN_SYSTEM.md) | 현재 스타일·컴포넌트 규칙, Lucide 아이콘, Storybook 사용법 |
| [개발 가이드](docs/DEVELOPMENT.md) | 로컬 실행, 검사·빌드, 기술 스택 및 API 사용법 |
| [시스템 아키텍처](docs/ARCHITECTURE.md) | 시나리오 실행, 캐릭터 상태·기억, 저장·복원 구조 |
| [게임 시스템 설계](docs/game_system.md) | 게임 규칙과 진행 시스템 |
| [프롤로그 시나리오](docs/scenarios/prologue.md) | 데모 시나리오 흐름과 분기 |
| [에셋 관리 가이드](docs/ASSET_MANAGEMENT.md) | 에셋 디렉터리와 등록·사용 규칙 |
| [에셋 라이선스](docs/ASSET_LICENSES.md) | 저장소에서 사용하는 에셋의 출처와 라이선스 |
| [배포 계획](docs/deploy.md) | 기존 배포 계획 문서 |
| [멀티 에이전트 아키텍처 설계서](docs/reports/architecture.md) | 제출 산출물: 에이전트 역할·작업 전달·구조 선택 이유 |
| [배포 및 장애 복구 보고서](docs/reports/deployment-recovery.md) | 제출 산출물: 배포 구성, 장애 감지·복구, 시험 결과 |
| [파이프라인 구현 결과 보고서](docs/reports/pipeline.md) | 제출 산출물: CI/CD 흐름, 검사 기준, 알림 |
