# 황태자 전하의 고백공격은 자동 재시도 됩니다

**His Highness the Crown Prince’s Confession Attack Will Automatically Retry**

황태자와 세 명의 히로인이 등장하는 LLM 적용 2D 비주얼 노벨입니다. 화면은 스마트폰 UI를 모사하지 않고, PC용 전형적인 비주얼 노벨 구성을 목표로 합니다. 게임 개요와 요구사항은 [PRD](PRD.md)를 참고하세요.

## 화면 방향

- **플랫폼:** 데스크톱 웹
- **화면 구성:** 배경과 캐릭터 스탠딩 일러스트, 대사·내레이션 창, 선택지
- **연출:** 장면 전환, 캐릭터 표정 변화, 선택에 따른 대화와 이야기 진행
- **제외 범위:** 가상 스마트폰과 모바일 화면 전용 UI

## 현재 구현 상태

현재 프런트엔드는 React, TypeScript, Vite 기반의 기본 화면 골격입니다. 미연시 화면과 상호작용은 아직 구현 중입니다.

API·게임 도메인 구현과 마이그레이션은 삭제됐지만, 백엔드 관련 잔여물이 남아 있습니다. `backend/app/settings.py`, 삭제된 모듈을 가져오는 백엔드 테스트, `backend/`의 패키지·Docker 설정이 있습니다. 루트에도 API·DB를 실행하는 Compose 설정, 백엔드용 Makefile 명령, DB·API 환경변수 예시, DB 초기화 스크립트, Vite의 `/api` 프록시가 남아 있습니다. Compose는 삭제된 `app.main`과 마이그레이션을 참조하므로 백엔드 개발 환경은 현재 동작하지 않습니다. `docs/DEVELOPMENT.md`와 `docs/deploy.md`도 기존 백엔드·DB 구성을 설명합니다.

## 프런트엔드 실행

Node.js 22.12 이상이 필요합니다.

```sh
npm ci --prefix frontend
npm run dev --prefix frontend
```

터미널에 표시되는 Vite 주소를 브라우저에서 엽니다. 프런트엔드 프로덕션 빌드는 `npm run build --prefix frontend`로 실행할 수 있습니다.

## 주요 경로

| 경로 | 내용 |
|---|---|
| `frontend/src/App.tsx` | 프런트엔드 앱 화면 |
| `frontend/src/index.css` | 전역 스타일 |
| `frontend/package.json` | 프런트엔드 개발·빌드 명령 |
| `docs/DEVELOPMENT.md` | 기존 개발 환경 문서. 백엔드 삭제 전 구성이 포함되어 현재 상태와 맞지 않는 부분이 있습니다. |
| `docs/deploy.md` | 기존 배포 계획 문서. 현재 실행 구성과 맞지 않을 수 있습니다. |
