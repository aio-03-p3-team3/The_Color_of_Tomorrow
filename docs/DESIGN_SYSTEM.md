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

필요한 UI는 재사용할 컴포넌트로 만든다. 새 UI 라이브러리를 도입할 때는 이 문서와 `frontend/package.json`을 함께 갱신한다.

## 스타일 규칙

- 컴포넌트는 기능 단위 폴더에 둔다. 화면 전용 스타일은 해당 기능의 CSS 파일에 작성한다.
- 클래스 이름은 기능 접두어와 요소 이름으로 구성한다. 시작 화면은 `.start-screen`, `.start-screen__menu`, `.start-menu-button`처럼 사용한다.
- 공통 버튼 동작이나 아이콘 배치처럼 여러 화면에서 재사용할 UI는 별도 React 컴포넌트로 분리한다. 색상이나 간격이 화면마다 달라지지 않도록 해당 컴포넌트에서 기본 규칙을 관리한다.
- 반응형 스타일은 같은 CSS 파일의 미디어 쿼리에 모은다. 작은 화면에서 배경 초점, 메뉴 폭, 정렬이 읽기와 조작을 해치지 않는지 확인한다.
- 포커스 표시를 제거하지 말고 `:focus-visible` 상태를 정의한다. 동작 애니메이션에는 `prefers-reduced-motion`을 고려한다.
- 이미지에는 의미가 있으면 한국어 대체 텍스트를 제공하고 장식용 아이콘과 장식 이미지는 보조 기술에서 숨긴다.
- 전역 초기화와 Tailwind 진입점은 `frontend/src/index.css`에서 관리한다. Storybook에도 같은 전역 스타일을 적용한다.

### 현재 시작 화면 스타일 예

시작 화면은 배경, 로고, 메뉴 배치와 선택 결과를 관리한다. 메뉴 버튼은 라벨, 아이콘, 강조 상태와 클릭 콜백을 props로 받고 [자체 CSS](../frontend/src/features/start-screen/StartMenuButton.css)를 불러와 단독으로 렌더링할 수 있다. 두 컴포넌트는 `index.css`의 `--font-game-title`을 공유한다. [StartScreen.tsx](../frontend/src/features/start-screen/StartScreen.tsx) · [StartMenuButton.tsx](../frontend/src/features/start-screen/StartMenuButton.tsx)

## Lucide 아이콘

아이콘은 `lucide-react`에서 컴포넌트로 가져온다. 이 저장소의 메뉴 버튼은 `Play`, `FolderOpen`, `Bookmark`, `Settings`, `Power`를 사용한다.

```tsx
import { Play } from 'lucide-react';

<button type="button">
  <Play aria-hidden="true" />
  처음부터
</button>
```

- 텍스트 라벨이 함께 있으면 아이콘에 `aria-hidden="true"`를 지정한다. 아이콘만 있는 조작 버튼에는 한국어 `aria-label`을 지정한다.
- 아이콘 크기와 스트로크는 주변 UI와 일관되게 정하고, 컬러는 `currentColor`를 사용해 버튼 상태를 따른다.
- 아이콘을 이모지나 직접 작성한 SVG 경로로 중복 제작하지 않는다. 컴포넌트가 전달하는 `className`, `strokeWidth`로 모양을 조정한다.
- 반복적으로 쓰는 아이콘은 화면마다 직접 조합하지 말고 공용 컴포넌트에 모은다.

## Storybook

Storybook 11은 앱과 같은 전역 CSS로 컴포넌트를 렌더링한다. `frontend/src`의 `*.stories.ts`와 `*.stories.tsx`를 탐색하며, 백엔드 없이 실행할 수 있다. [탐색과 애드온 설정](../frontend/.storybook/main.ts) · [공통 미리보기 설정](../frontend/.storybook/preview.ts)

### 실행

저장소 루트에서 의존성을 설치한 뒤 개발 서버를 실행한다.

```sh
make install-frontend
npm run storybook --prefix frontend
```

브라우저에서 [http://127.0.0.1:6006](http://127.0.0.1:6006)을 연다. 서버는 터미널에서 `Ctrl+C`로 종료한다.

### 개발 원칙

| 조사한 사례 | 프로젝트 적용 |
| --- | --- |
| GitLab은 컴포넌트 옆에 스토리를 두고, props나 이벤트에 따라 UI가 달라지는 주요 상태를 예제로 제공한다. [GitLab Storybook 가이드](https://docs.gitlab.com/development/fe_guide/storybook/) | 컴포넌트 이름을 케밥 표기법으로 바꾼 `*.stories.tsx`를 같은 폴더에 두고, `게임/메뉴 버튼`처럼 사이드바에서 기능과 이름으로 찾게 한다. |
| Pajamas는 사용 지침과 인터랙티브한 props 예제를 제공한다. [Pajamas 개발 가이드](https://design.gitlab.com/get-started/develop/) | `tags: ['autodocs']`로 Docs를 만들고 컴포넌트의 용도, props 설명과 실제 입력값을 같은 스토리 파일에서 관리한다. |
| Storybook은 `args`로 UI 상태를 재현하고 `play`에서 동작 결과를 검증한다. [Args](https://storybook.js.org/docs/writing-stories/args) · [상호작용 테스트](https://storybook.js.org/docs/writing-tests/interaction-testing) | 기본값은 `meta.args`에 두고 각 사례에서 달라지는 값만 덮어쓴다. 대표 동작은 `play`로 실행해 결과가 화면에 표시되거나 콜백이 호출되는지 확인한다. |

### 새 컴포넌트에 적용하기

1. 컴포넌트가 사용하는 CSS를 컴포넌트에서 불러온다. 화면에는 배치와 화면 상태를 두고, 버튼처럼 반복되는 UI는 라벨이나 강조 여부를 props로 받는다.
2. `StartMenuButton.tsx` 옆의 `start-menu-button.stories.tsx`처럼 파일을 만들고 아래 예제의 `component`, `title`, `args`를 바꾼다. `satisfies Meta<typeof 컴포넌트>`와 `StoryObj<typeof meta>`로 타입을 확인한다. 편집 가능한 props는 `argTypes`에 컨트롤과 설명을 적고, 이벤트에는 `fn()`을 연결한다. [TypeScript 스토리](https://storybook.js.org/docs/writing-stories/typescript) · [Autodocs](https://storybook.js.org/docs/writing-docs/autodocs)
3. 기본 스토리를 먼저 만들고, 컴포넌트에 실제로 존재하는 상태 중 사용자가 다르게 경험하는 상태를 추가한다. 예를 들어 버튼은 기본과 강조, 데이터 화면은 로딩·빈 결과·오류를 담는다. 데이터가 필요하면 파일 안의 고정 예제 데이터나 목 응답을 사용한다. 화면 단위의 반응형 사례는 `layout: 'fullscreen'`과 `globals.viewport`를 사용한다. [Viewport](https://storybook.js.org/docs/essentials/viewport)
4. 대표 동작을 `play`로 검증한다. `canvas.getByRole`과 사용자에게 보이는 한국어 라벨로 요소를 찾고, 키보드나 클릭을 사용해 결과를 확인한다. 앱과 스토리에서 같은 사용자 경로를 재현한다.

```tsx
import type { Meta, StoryObj } from '@storybook/react-vite';
import { fn } from 'storybook/test';
import { StartMenuButton } from './StartMenuButton';

const meta = {
  title: '게임/메뉴 버튼',
  component: StartMenuButton,
  tags: ['autodocs'],
  args: { children: '이어하기', icon: 'folder', emphasized: false, onClick: fn() },
} satisfies Meta<typeof StartMenuButton>;

type Story = StoryObj<typeof meta>;

// biome-ignore lint/style/noDefaultExport: Storybook reads the story metadata from the default export.
export default meta;

export const Default: Story = { name: '기본' };

export const Emphasized: Story = {
  name: '강조',
  args: { children: '처음부터', icon: 'play', emphasized: true },
};
```

### Storybook에서 검토하기

| 사이드바 | 확인 항목 |
| --- | --- |
| **게임 → 메뉴 버튼** | `Docs`에서 props 설명을 읽고, `기본`의 `Controls`에서 라벨·아이콘·강조 여부를 바꿔 본다. `강조`에서 주 동작의 모양을 확인하고 `키보드 활성화`의 `Interactions`에서 Tab으로 포커스한 버튼이 Space로 활성화되는지 확인한다. [버튼 스토리](../frontend/src/features/start-screen/start-menu-button.stories.tsx) |
| **게임 → 시작 화면** | `기본`에서 전체 배치를, `모바일`에서 좁은 화면의 로고와 메뉴를 확인한다. `키보드 메뉴 선택`의 `Interactions`에서 메뉴 간 포커스 이동과 Enter 입력 후 상태 메시지를 확인한다. [화면 스토리](../frontend/src/features/start-screen/start-screen.stories.tsx) |
| **게임 → 대화 화면** | `인물 대사`에서 이름표와 워터마크를, `내레이션`에서 이름표가 없는 상태를 확인한다. `모바일`에서는 긴 문장이 조작 영역과 겹치지 않는지 확인한다. `키보드 진행과 대화 기록`은 Enter 진행과 기록 창 닫기 후 포커스 복귀를 검증한다. [대화 화면 스토리](../frontend/src/features/dialogue/dialogue-screen.stories.tsx) |

변경한 스토리에서 `Accessibility` 패널을 실행하고, Tab 이동 순서와 보이는 포커스 표시를 직접 확인한다. 반응형 UI는 모바일 폭에서 텍스트나 조작 요소가 잘리거나 가로 스크롤이 생기는지 확인한다. 스크린 리더가 상태를 읽어야 하는 화면에서는 상태 영역이 선택 결과를 전달하는지도 확인한다. [Storybook 접근성 테스트](https://storybook.js.org/docs/writing-tests/accessibility-testing)

### 정적 빌드

변경을 마치면 저장소 루트에서 타입, 테스트와 정적 빌드를 확인한다.

```sh
npm run typecheck --prefix frontend
npm run test --prefix frontend
npm run build-storybook --prefix frontend
```

정적 빌드 결과는 `frontend/storybook-static/`에 생성된다. 브라우저에서 스토리 상호작용이나 접근성 검사 결과를 보려면 개발 서버를 실행하거나 정적 빌드 결과를 HTTP로 서빙한다. [정적 Storybook 배포](https://storybook.js.org/docs/sharing/publish-storybook)
