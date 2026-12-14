# 디자인 개발 시스템

이 문서는 현재 프런트엔드 구현에 적용하는 스타일, 컴포넌트, 아이콘, 스토리북 규칙을 정리한다. 게임의 장기적인 시각 방향과 화면 설계는 [DESIGN.md](../DESIGN.md), 플레이 기능과 구현 상태는 [PRD](PRD.md)를 참고한다.

## 현재 프런트엔드 기준

| 항목 | 현재 기준 |
| --- | --- |
| 앱 | React 19, TypeScript, Vite |
| 스타일 | Tailwind CSS v4와 화면별 CSS |
| 아이콘 | `lucide-react` |
| 컴포넌트 미리보기 | Storybook React + Vite |
| UI 언어 | 한국어 |

shadcn/ui는 현재 프로젝트 의존성이 아니다. 필요한 UI는 재사용할 컴포넌트로 만들고, 새 UI 라이브러리를 도입할 때는 이 문서와 실제 `frontend/package.json`을 함께 갱신한다.

## 스타일 규칙

- 컴포넌트는 기능 단위 폴더에 둔다. 화면 전용 스타일은 해당 기능의 CSS 파일에 작성한다.
- 클래스 이름은 기능 접두어와 요소 이름으로 구성한다. 시작 화면은 `.start-screen`, `.start-screen__menu`, `.start-menu-button`처럼 사용한다.
- 공통 버튼 동작이나 아이콘 배치처럼 여러 화면에서 재사용할 UI는 별도 React 컴포넌트로 분리한다. 색상이나 간격이 화면마다 달라지지 않도록 해당 컴포넌트에서 기본 규칙을 관리한다.
- 반응형 스타일은 같은 CSS 파일의 미디어 쿼리에 모은다. 작은 화면에서 배경 초점, 메뉴 폭, 정렬이 읽기와 조작을 해치지 않는지 확인한다.
- 포커스 표시를 제거하지 말고 `:focus-visible` 상태를 정의한다. 동작 애니메이션에는 `prefers-reduced-motion`을 고려한다.
- 이미지에는 의미가 있으면 한국어 대체 텍스트를 제공하고 장식용 아이콘과 장식 이미지는 보조 기술에서 숨긴다.
- 전역 초기화와 Tailwind 진입점은 `frontend/src/index.css`에서 관리한다. Storybook에도 같은 전역 스타일을 적용한다.

### 현재 시작 화면 스타일 예

시작 화면은 [StartScreen.css](../frontend/src/features/start-screen/StartScreen.css)에서 배경, 로고, 반응형 배치와 메뉴 상태를 정의한다. 반복 버튼은 [StartMenuButton.tsx](../frontend/src/features/start-screen/StartMenuButton.tsx)에서 라벨, 아이콘, 강조 상태를 함께 렌더링한다. 이 화면은 기존 디자인 방향에 맞춘 현재 구현 예이며, 다른 UI에도 같은 구조를 무조건 복사하지 말고 공통 동작을 컴포넌트로 추출한다.

## Lucide 아이콘

아이콘은 `lucide-react`에서 컴포넌트로 가져온다. 이 저장소의 메뉴 버튼은 `Play`, `FolderOpen`, `Settings`, `LogOut`을 사용한다.

```tsx
import { Play } from 'lucide-react';

<button type="button" aria-label="시작하기">
  <Play aria-hidden="true" />
  시작하기
</button>
```

- 텍스트 라벨이 함께 있으면 아이콘에 `aria-hidden="true"`를 지정한다. 아이콘만 있는 조작 버튼에는 한국어 `aria-label`을 지정한다.
- 아이콘 크기와 스트로크는 주변 UI와 일관되게 정하고, 컬러는 `currentColor`를 사용해 버튼 상태를 따른다.
- 아이콘을 이모지나 직접 작성한 SVG 경로로 중복 제작하지 않는다. 컴포넌트가 전달하는 `className`, `strokeWidth`로 모양을 조정한다.
- 반복적으로 쓰는 아이콘은 화면마다 직접 조합하지 말고 공용 컴포넌트에 모은다.

## Storybook

Storybook은 React 컴포넌트를 앱과 분리해 렌더링하고 다양한 UI 상태를 확인하는 도구다. 이 저장소는 Storybook 11의 `@storybook/react-vite`를 사용한다. 설정은 [`frontend/.storybook/main.ts`](../frontend/.storybook/main.ts)에서 `frontend/src/**/*.stories.@(ts|tsx)` 파일을 탐색하고, [`frontend/.storybook/preview.ts`](../frontend/.storybook/preview.ts)에서 전역 CSS를 불러온다. Storybook은 백엔드 없이 실행할 수 있다.

### 실행

저장소 루트에서 의존성을 설치한 뒤 개발 서버를 실행한다.

```sh
make install-frontend
npm run storybook --prefix frontend
```

브라우저에서 [http://127.0.0.1:6006](http://127.0.0.1:6006)을 연다. 서버는 터미널에서 `Ctrl+C`로 종료한다.

### 스토리 작성

스토리는 컴포넌트 파일 옆에 `<이름>.stories.tsx`로 둔다. 파일의 기본 export는 `Meta`로 컴포넌트와 분류를 선언하고, 이름 있는 export는 화면 사례를 정의한다. 컴포넌트에 props가 있으면 각 스토리의 `args`로 대표 상태를 전달한다.

```tsx
import type { Meta, StoryObj } from '@storybook/react-vite';
import { StartScreen } from './StartScreen';

const meta = {
  title: '게임/시작 화면',
  component: StartScreen,
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof StartScreen>;

export default meta;

type Story = StoryObj<typeof meta>;

export const Default: Story = {};
```

`title`은 사이드바에서 보이는 분류, `component`는 렌더링할 React 컴포넌트다. 화면을 뷰포트 전체에 표시할 때 `layout: 'fullscreen'`을 지정한다. 실제 예시는 [`start-screen.stories.tsx`](../frontend/src/features/start-screen/start-screen.stories.tsx)에서 확인한다.

### 정적 빌드

정적 Storybook을 만들려면 저장소 루트에서 실행한다.

```sh
npm run build-storybook --prefix frontend
```

기본 결과 경로는 `frontend/storybook-static/`이다. 이 명령은 정적 파일을 생성하며 개발 서버를 시작하지 않는다.

공식 문서: [React + Vite](https://storybook.js.org/docs/get-started/frameworks/react-vite) · [스토리 작성](https://storybook.js.org/docs/writing-stories) · [정적 Storybook 배포](https://storybook.js.org/docs/sharing/publish-storybook)
