# 황태자 전하의 고백공격은 자동 재시도 됩니다

**His Highness the Crown Prince’s Confession Attack Will Automatically Retry**

황태자와 세 명의 히로인이 등장하는 LLM 적용 2D 비주얼 노벨입니다. PC용 전형적인 비주얼 노벨 구성을 목표로 합니다.

## 화면 방향

- **플랫폼:** 데스크톱 웹
- **화면 구성:** 배경과 캐릭터 스탠딩 일러스트, 대사·내레이션 창, 선택지
- **연출:** 장면 전환, 캐릭터 표정 변화, 선택에 따른 대화와 이야기 진행

## 현재 구현 상태

현재 프런트엔드는 React, TypeScript, Vite 기반의 기본 화면 골격입니다. 미연시 화면과 상호작용은 아직 구현 중입니다.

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
