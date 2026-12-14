# DESIGN.md — 조선풍 로맨스 비주얼 노벨 UI

> **현대적으로 재해석한 조선, 한지 위에 피어나는 감정.**
>
> 이 문서는 기존 UI 목업을 실제 게임 화면으로 구현하기 위한 디자인 계약이다. 디자이너, 프론트엔드 개발자 및 코딩 에이전트는 이 문서를 공통 기준으로 사용한다.

## 1. 목표와 범위

- 장르: 한국 조선풍 2D 로맨스 비주얼 노벨.
- 기술 기준: React + TypeScript + shadcn/ui + Tailwind CSS v4 + Lucide React.
- 기준 화면: 1920 × 1080, 16:9, PC 우선. 작은 화면에서는 반응형으로 재배치한다.
- UI 언어: 한국어. 한자, 일본식 장식 및 불필요한 영문 UI를 사용하지 않는다.
- 구현 대상: 타이틀, 대화, 선택지, 대화 기록, 저장/불러오기, 설정, 확인창.
- 레퍼런스의 핵심: 밝은 한지 패널, 검은 붓터치 이름표, 창호 모서리, 왼쪽 운문, 오른쪽 매화, 연지색 강조, 상단 기능 버튼.
- 추가 요구사항: 대화창 중앙에 조선 국왕의 오조룡보(五爪龍補)를 은은한 워터마크로 배치한다.

shadcn/ui는 접근 가능한 입력·버튼·모달의 기반으로 사용한다. 게임의 대화창, 이름표, 문양과 장식은 별도의 게임 전용 컴포넌트로 제작한다. 기본 shadcn 대시보드의 외형을 그대로 사용하지 않는다.

## 2. 아트 디렉션

| 항목 | 기준 |
| --- | --- |
| 분위기 | 서정적, 우아함, 담백함, 로맨틱함 |
| 조형 | 가늘고 정제된 직선 + 자연스러운 붓의 불규칙성 |
| 질감 | 밝은 닥종이 섬유와 은은한 먹 번짐. 누렇게 바랜 고서 느낌은 지양 |
| 문양 | 조선 왕실 용보, 창호, 운문, 매화를 단순화하여 사용 |
| 계층 | 캐릭터와 배경 일러스트가 주인공. UI는 이야기를 보조 |
| 전통성 | 현대적인 레이아웃 70%, 전통 질감·조형 30%를 목표로 함 |
| 입체감 | 얇은 외곽선, 중첩된 테두리와 약한 그림자만 사용 |

### 필수 규칙

- 대사는 실제 HTML 텍스트로 렌더링한다. 글자가 포함된 배경 이미지를 사용하지 않는다.
- 한지, 문양, 붓터치, 왕실 용보, 매화는 독립 에셋으로 유지한다.
- 오조룡보는 국왕의 실제 곤룡포 문양을 근거로 제작한다. 임의의 용 일러스트, 봉황, 현대 국가 상징으로 대체하지 않는다.
- 문양은 대사의 대비를 떨어뜨리지 않아야 한다. 장식이 본문 위에 올라오지 않도록 한다.
- 과한 금박, 궁중풍 두꺼운 액자, 글로우, 유리 효과, 큰 둥근 카드, 전면 노이즈를 금지한다.
- 상단 조작부와 설정은 현대적으로 간결하게 유지한다.

## 3. 디자인 토큰

### 3.1 색상

| 이름 | HEX | 역할 |
| --- | --- | --- |
| Hanji / 한지 | `#F2EBDD` | 패널 기본 표면, 밝은 텍스트 |
| Ink / 먹 | `#262522` | 대사, 이름표, 주요 선택 |
| Rouge / 연지 | `#A34B45` | 활성화, 다음 표시, 중요 선택 |
| Celadon / 청자 | `#718E85` | 감정 상태와 장식용 보조색 |
| Pale Gold / 담금 | `#B5A184` | 전통 문양, 장식 테두리 |
| Light Ink / 담묵 | `#A39E96` | 비활성 장식 |
| Paper Deep | `#E6D8C2` | 메뉴의 보조 표면 |
| Paper Hover | `#E9DDC9` | 보조 버튼 hover |
| Muted Text | `#665D50` | 보조 설명 및 작은 텍스트 |
| Strong Border | `#89775F` | 조작 가능한 입력 외곽선 |
| Active Rouge | `#873D38` | 밝은 글자를 올리는 활성 배경 |
| Scene Backdrop | `#211D19` | 화면 바깥 여백, 장면 암전 |

담금색·청자색·담묵색은 장식 색상이며 작은 본문 텍스트에는 사용하지 않는다. 활성 상태의 연지색 배경은 `#873D38`로 어둡게 만들어 가독성을 확보한다.

### 3.2 shadcn/ui 테마

`components.json`의 `tailwind.cssVariables`는 `true`로 설정한다. Tailwind v4의 `@theme inline` 매핑을 유지하고, 기존 생성 파일의 공통 토큰 값을 다음과 같이 변경한다. 이미 초기화된 프로젝트에서는 import, alias, 애니메이션 설정을 덮어쓰지 않는다.

```css
/* globals.css — 기존 shadcn scaffold에 병합 */
:root {
  color-scheme: light;

  --background: #F2EBDD;
  --foreground: #262522;
  --card: #F2EBDD;
  --card-foreground: #262522;
  --popover: #F2EBDD;
  --popover-foreground: #262522;
  --primary: #262522;
  --primary-foreground: #F2EBDD;
  --secondary: #E6D8C2;
  --secondary-foreground: #262522;
  --muted: #E9DDC9;
  --muted-foreground: #665D50;
  --accent: #873D38;
  --accent-foreground: #F2EBDD;
  --destructive: #873D38;
  --destructive-foreground: #F2EBDD;
  --border: #B5A184;
  --input: #89775F;
  --ring: #873D38;
  --radius: 0.25rem;

  --ink: #262522;
  --hanji: #F2EBDD;
  --rouge: #A34B45;
  --celadon: #718E85;
  --ornament: #B5A184;
  --light-ink: #A39E96;
  --scene-backdrop: #211D19;
  --opacity-paper-texture: 20%;
  --opacity-watermark: 8%;
  --opacity-cloud: 35%;
  --opacity-plum: 85%;
  --opacity-ornament-compact: 16%;

  --font-dialogue: "MaruBuri", "Noto Serif KR", serif;
  --font-interface: "Pretendard", "Noto Sans KR", sans-serif;
  --font-title: "Nanum Brush Script", "MaruBuri", serif;
}

@theme inline {
  --color-background: var(--background);
  --color-foreground: var(--foreground);
  --color-card: var(--card);
  --color-card-foreground: var(--card-foreground);
  --color-popover: var(--popover);
  --color-popover-foreground: var(--popover-foreground);
  --color-primary: var(--primary);
  --color-primary-foreground: var(--primary-foreground);
  --color-secondary: var(--secondary);
  --color-secondary-foreground: var(--secondary-foreground);
  --color-muted: var(--muted);
  --color-muted-foreground: var(--muted-foreground);
  --color-accent: var(--accent);
  --color-accent-foreground: var(--accent-foreground);
  --color-destructive: var(--destructive);
  --color-destructive-foreground: var(--destructive-foreground);
  --color-border: var(--border);
  --color-input: var(--input);
  --color-ring: var(--ring);

  --color-ink: var(--ink);
  --color-hanji: var(--hanji);
  --color-rouge: var(--rouge);
  --color-celadon: var(--celadon);
  --color-ornament: var(--ornament);
  --color-light-ink: var(--light-ink);
  --color-scene-backdrop: var(--scene-backdrop);
  --font-sans: var(--font-interface);
  --font-serif: var(--font-dialogue);
  --font-brush: var(--font-title);

  /* 대화 화면 전용 레이아웃 토큰: 컴포넌트 className에서 임의 숫자를 반복하지 않는다. */
  --spacing-stage: min(100%, calc(100dvh * 16 / 9));
  --spacing-stage-gutter-x: 2.0833cqw;
  --spacing-stage-bottom: 1.6667cqw;
  --spacing-dialogue: 14.5833cqw;
  --spacing-dialogue-compact: 152px;
  --spacing-dialogue-copy-x: 13.3333cqw;
  --spacing-dialogue-copy-top: 3.125cqw;
  --spacing-dialogue-copy-bottom: 2.0833cqw;
  --spacing-dialogue-copy-x-compact: 8%;
  --spacing-dialogue-copy-top-compact: 32px;
  --spacing-dialogue-copy-bottom-compact: 46px;
  --spacing-dialogue-paper-tile: 53.33cqw;
  --spacing-watermark: 12.5cqw;
  --spacing-watermark-compact: min(180px, 36%);
  --spacing-watermark-cap: 95%;
  --spacing-frame-inner: 0.35cqw;
  --spacing-cloud-left: 1.04cqw;
  --spacing-cloud-bottom: 0.73cqw;
  --spacing-plum-width: 11.46cqw;
  --spacing-plum-right: 0.625cqw;
  --spacing-plum-bottom: 0.42cqw;
  --spacing-nameplate-left: 2.9167cqw;
  --spacing-nameplate-overlap: 2.6042cqw;
  --spacing-nameplate-width: 20.8333cqw;
  --spacing-nameplate-width-compact: max(160px, 20.8333cqw);
  --spacing-nameplate-height: 4.1667cqw;
  --spacing-nameplate-height-compact: 44px;
  --spacing-nameplate-padding: 2.5cqw;
  --spacing-nameplate-compact-overlap: 25px;
  --spacing-flower-left: 0.625cqw;
  --spacing-flower-top: 0.4167cqw;
  --spacing-flower-width: 3.65cqw;
  --spacing-next-right: 14.375cqw;
  --spacing-next-bottom: 0.8333cqw;
  --spacing-next-icon: 1.67cqw;
  --text-dialogue: clamp(20px, 1.98cqw, 44px);
  --text-dialogue--line-height: 1.58;
  --text-nameplate: clamp(18px, 1.77cqw, 40px);
  --text-nameplate--line-height: 1.3;
  --tracking-dialogue: -0.015em;
  --radius-panel: 2px;
  --shadow-panel: 0 4px 16px rgb(38 37 34 / 14%);
  --container-game-compact: 60rem;
}
```

기존 shadcn의 radius·sidebar·chart 등 나머지 토큰은 필요에 따라 보존한다. 이 게임은 장면의 밤낮과 UI 테마를 분리한다. 밤 장면에서도 대화창은 밝은 한지를 유지하며, 시스템 다크 모드에 따라 자동 반전하지 않는다.

### 3.3 구현 값과 토큰

- 컴포넌트 `className`에는 색상 코드, 임의의 픽셀·비율·투명도·레이어 값을 직접 반복해서 쓰지 않는다. 기존 shadcn 의미 토큰, Tailwind 기본 유틸리티, 또는 `@theme inline`의 게임 전용 토큰을 우선 사용한다.
- 반복되거나 디자인 기준을 나타내는 값은 의미 있는 이름으로 한 번 정의하고 `bg-hanji`, `px-dialogue-copy-x`, `@max-game-compact/stage:`처럼 사용한다. 공통 scale에 없는 값도 필요하면 먼저 토큰으로 등록한다.
- `break-keep`, `wrap-anywhere`, `size-11`처럼 목적에 맞는 표준 Tailwind 유틸리티가 있으면 임의 속성값보다 이를 사용한다.
- 아트보드 좌표, 색상표, 폰트 크기표에 정의한 숫자는 디자인 기준값으로 유지한다. 컴포넌트에서 사용할 때는 대응하는 토큰에 연결한다.
- 에셋 경로, 대사, 접근성 라벨처럼 디자인 토큰이 될 수 없는 콘텐츠 문자열은 컴포넌트에서 참조할 수 있다. 단 한 번 쓰이는 예외 값은 별도 토큰을 무조건 만들지 말고, 의미와 재사용 가능성을 먼저 판단한다.

### 3.4 글꼴

| 역할 | 서체 | 굵기 | 1920 기준 크기 / 줄높이 |
| --- | --- | --- | --- |
| 타이틀 | 나눔손글씨 붓 또는 별도 로고 | 400 | 96 / 112px |
| 화면 제목 | 마루 부리 | 700 | 44 / 60px |
| 캐릭터 이름 | 마루 부리 | 700 | 34 / 46px |
| 대사 | 마루 부리 | 400 | 38 / 60px |
| 독백 | 마루 부리 | 400 | 34 / 54px |
| 선택지 | 마루 부리 | 500 | 30 / 44px |
| 기능 버튼 | Pretendard | 500 | 22 / 32px |
| 설정 라벨·설명 | Pretendard | 400–500 | 24 / 34px |
| 저장 정보 | Pretendard | 400 | 18 / 26px |

- 대사 자간 `-0.015em`, 인터페이스 자간 `0`, 제목 자간 `-0.025em`.
- `lang="ko"`, `word-break: keep-all`, `overflow-wrap: anywhere`로 한글 줄바꿈을 관리한다.
- 본문에는 붓글씨체를 쓰지 않는다. 독백은 크기와 색으로 구분하며 실제로 존재하지 않는 이탤릭 폰트를 강제로 합성하지 않는다.
- 폰트는 정식 배포본을 사용하여 WOFF2로 로컬 호스팅한다. 실제 파일명과 `@font-face`의 굵기를 맞춘다.
- 대사의 텍스트 크기 설정(100%, 115%, 130%)을 제공한다. 글자가 넘치면 다음 대사 페이지로 나누고 잘라내지 않는다.

### 3.5 여백·외곽선·그림자

- 기본 간격 단위: 4px. 권장 scale: 4, 8, 12, 16, 24, 32, 48, 64, 96px.
- 외부 패널 반경: 4px 이하. 모서리 장식 자체에 부드러운 라운딩을 추가하지 않는다.
- 테두리: 1–2px. 대화창은 이중선 구조.
- 패널 그림자: `0 4px 16px rgb(38 37 34 / 14%)`.
- 일반 버튼: 평면. 선택지와 이름표의 붓결만 비정형 실루엣을 허용한다.
- 포커스 링: 2px, 3px offset, 연지색 또는 해당 배경과 대비되는 색상.

## 4. 에셋 제작 명세

모든 경로는 `public/assets/ui/` 기준이다. 아래 파일명은 구현 계약이며 실제 파일을 제공하거나 수집한 상태를 뜻하지 않는다.

| 파일명 | 형식 / 원본 크기 | 제작 및 사용 |
| --- | --- | --- |
| `textures/hanji.webp` | WebP 또는 PNG, 2048² | 밝은 한지, 반복 가능하도록 가공. 타일 이음새 없음 |
| `textures/ink-reveal.png` | PNG, 1024² | 회색조 먹 번짐 마스크, 알파 또는 명도 기준 명시 |
| `brushes/nameplate.png` | 투명 PNG, 1024×256 | 검은 가로 붓터치, 글자 없음 |
| `brushes/choice-active.png` | 투명 PNG, 1024×192 | 연지색 붓터치, 글자 없음 |
| `brushes/heading.png` | 투명 PNG, 1024×256 | 제목 장식용 검은 붓터치 |
| `frames/dialogue-frame.svg` | SVG, viewBox 1840×280 | 이중 외곽선과 절제된 창호 모서리 |
| `frames/panel-frame.svg` | SVG | 메뉴 및 모달 프레임, 반응형 테두리 |
| `ornaments/lattice-corner.svg` | SVG, viewBox 0 0 96 96 | 모서리 장식, 회전·반전하여 재사용 |
| `ornaments/cloud-left.svg` | SVG, viewBox 0 0 280 180 | 운문, 담금색 선 |
| `ornaments/plum-branch.png` | 투명 PNG, 768² | 우측 하단으로 뻗는 매화 가지 |
| `ornaments/plum-flower.png` | 투명 PNG, 256² | 이름표 좌측 꽃 장식 |
| `ornaments/plum-petal.png` | 투명 PNG, 128² | 선택적 장면 파티클 |
| `ornaments/royal-dragon.svg` | SVG 권장, viewBox 0 0 512 512 | 원형 오조룡보, 단색 벡터 |
| `ornaments/lotus.svg` | SVG, viewBox 0 0 128 128 | 보조 장식, 필요할 때만 사용 |
| `icons/` | SVG 또는 lucide-react | 기록·자동·넘기기·저장·설정·닫기 |
| `fonts/` | WOFF2 | 마루 부리, Pretendard, 나눔손글씨 붓 |

**SVG 규칙:** viewBox 포함, 불필요한 metadata 제거, 스크립트·외부 리소스 금지, 의미 없는 clipping 제거. 단색 벡터는 편집 가능한 path 기반으로 제작한다. 외부 `<img>`로 쓰는 SVG의 색상은 파일에 지정하거나 CSS mask로 적용한다(`currentColor`가 부모에서 전달된다고 가정하지 않는다).

**PNG 규칙:** 투명 배경, sRGB, 흰색 헤일로 제거, 그림자와 글자 미포함. 수묵 및 붓결은 억지로 벡터화하지 않는다.

**라이선스:** 박물관 및 문화포털 이미지의 권리 조건을 개별 확인한다. 상업 이용과 수정이 모두 허용되는 자료만 사용하고, 출처 표시 조건과 게임 내 크레딧을 `ASSET_LICENSES.md`에 기록한다. 원본 사진 자체를 허가 없이 패키징하지 않는다.

## 5. 대화 화면 — 핵심 레이아웃

### 5.1 기준 좌표

아래 수치는 1920×1080 아트보드 기준의 권장 설계값이다. 좌표 원점은 좌측 상단.

```text
1920 × 1080
┌────────────────────────────────────────────────────────────────┐
│ [ 첫 번째 이야기 ]            [기록 자동 넘기기 저장 설정]   │
│                                                                │
│                 배경 일러스트 / 캐릭터 스프라이트              │
│                                                                │
│                                                                │
│  [매화 · 도윤 / 검은 붓터치 이름표]                            │
│ ╔════════════════════════════════════════════════════════════╗ │
│ ║       조금 더, 이대로 머물고 싶군요.                       ║ │
│ ║ 운문   아직은 그대와 헤어지고 싶지 않습니다.          매화 ║ │
│ ║              (중앙 오조룡보 워터마크)             ∨        ║ │
│ ╚════════════════════════════════════════════════════════════╝ │
└────────────────────────────────────────────────────────────────┘
```

| 요소 | X / Y | 너비 × 높이 | 정렬 |
| --- | --- | --- | --- |
| 배경 | 0 / 0 | 1920 × 1080 | 전체 |
| 캐릭터 | 장면 데이터에 따름 | 스프라이트 원본 비율 | 기본 하단 중앙 |
| 챕터 표시 | 32 / 24 | 최소 248 × 56 | 좌측 상단 |
| 기능 버튼 그룹 | 우측 여백 32 / 24 | 내용 기반, 최대 760 × 56 | 우측 상단 |
| 대화창 | 40 / 768 | 1840 × 280 | 하단 여백 32 |
| 이름표 | 패널 기준 56 / -50 | 400 × 80 | 왼쪽 상단에 겹침 |
| 대사 영역 | 패널 기준 256 / 60 | 1328 × 180 | 좌측 정렬 |
| 왕실 용보 | 패널 기준 중앙 | 240 × 240 | 패널 정중앙 |
| 운문 | 패널 기준 20 / 하단 14 | 220 × 145 | 좌측 하단 |
| 매화 가지 | 패널 우측 12 / 하단 8 | 220 × 220 | 우측 하단 |
| 다음 표시 | 패널 우측 276 / 하단 24 | 48 × 48 (클릭 영역) | 하단 우측 |

대사 영역은 기본 크기에서 3줄까지 수용한다. 긴 대사는 타이핑 전에 페이지를 나누고, 이름표와 다음 표시를 침범하지 않도록 한다. 장식 영역을 피하도록 텍스트의 좌우 여백을 확보한다.

### 5.2 레이어와 합성

| z-index | 레이어 | 규칙 |
| --- | --- | --- |
| 0 | 장면 배경 | 원본 비율, `object-fit: cover` 또는 장면별 crop |
| 10 | 캐릭터 스프라이트 | 하단 기준, UI와 별도 |
| 20 | 장면 효과 | 꽃잎, 조명, 필요한 경우만 |
| 30 | 대화창 한지 표면 | 불투명한 기본색 + 미세 종이 질감 |
| 31 | 왕실 용보 | 대화창의 중심, 텍스트 뒤 |
| 32 | 외곽선·운문·매화 | 별도 절대 위치 레이어 |
| 33 | 대사·다음 표시 | 항상 장식 위 |
| 34 | 이름표 | 대화창 상단을 넘어 나오도록 배치 |
| 40 | 상단 기능 버튼 | 장면 내 입력 가능 영역 |
| 50 | 선택지·선택지 배경 | 활성 시 다음 대사 입력 잠금 |
| 모달 | 기록·저장·설정 | shadcn Dialog portal, 장면 위 |
| 알림 | 저장 완료 등 | 모달과 충돌하지 않는 위치 |

문양과 텍스처에는 `pointer-events: none`, `aria-hidden="true"`, 장식 이미지에는 `alt=""`를 사용한다. 대화창 프레임은 중앙을 늘려도 모서리 장식의 형태가 변형되지 않도록 9-slice 또는 분리된 네 모서리 방식으로 구현한다.

### 5.3 질감 및 왕실 용보

- 기본 표면: `#F2EBDD`, 일반 대화창은 불투명하게 유지.
- 한지: multiply 기준 15–25% opacity. 중앙 대사 영역의 질감은 약하게 유지.
- 용보: 240px, 중앙 정렬, 단색 담금색 `#B5A184`, 기본 opacity 8%, 허용 5–10%. 대사 뒤의 워터마크.
- 왕실 용보는 국왕의 오조룡보를 바탕으로 원형 외곽과 용의 발톱·몸통이 유지되도록 단순화한다.
- 화면 폭이 줄면 용보를 180px 수준으로 축소하고 위치는 중앙을 유지한다. 가독성 때문에 필요할 경우 불투명도를 낮춘다.
- 운문: 선 형태, opacity 25–40%. 매화: 수묵화에 가까운 색채와 작은 붉은 꽃, opacity 70–90%.
- 프레임: 가는 이중선, 창호 장식은 모서리 한정. 문양을 전체 테두리에 반복하지 않는다.

## 6. shadcn 컴포넌트 매핑

기존 프로젝트의 shadcn 프리미티브(Base UI 또는 Radix UI)를 유지한다. 서로 다른 프리미티브를 혼용하지 않는다. 새 프로젝트 예시 설치 명령:

```bash
pnpm dlx shadcn@latest add button dialog alert-dialog card tabs slider switch radio-group scroll-area separator tooltip
```

| 게임 컴포넌트 | 기반 | 구현 규칙 |
| --- | --- | --- |
| `GameStage` | 커스텀 | 장면, 스프라이트, 입력과 UI 오버레이의 컨테이너 |
| `HanjiPanel` | 커스텀 또는 Card 래퍼 | 종이, 프레임, 장식 슬롯. Card 기본 radius/padding/shadow 재설정 |
| `DialogueBox` | HanjiPanel + 실제 텍스트 | 대사, 페이지, 화자, 다음 표시. Dialog 모달을 사용하지 않음 |
| `BrushNameplate` | 커스텀 | 붓 이미지 + 실제 한글 이름 |
| `RoyalWatermark` | 커스텀 | 중앙 장식, 포인터·접근성 트리에서 제외 |
| `QuickMenu` | Button + Tooltip | 기록, 자동, 넘기기, 저장, 설정 |
| `ChoiceList` / `ChoiceButton` | Button | 세로 목록, 단일 실행형 선택. 키보드 포커스 지원 |
| `TitleMenu` | Button | 이어서 하기, 처음부터, 불러오기, 설정, 게임 종료(지원 환경만) |
| `SaveLoadDialog` | Dialog + Tabs + Card | 저장/불러오기 슬롯 |
| `HistoryDialog` | Dialog + ScrollArea | 화자와 대사 기록 |
| `SettingsDialog` | Dialog + Tabs + Slider + Switch + RadioGroup | 탭·슬라이더·토글·라디오 |
| `ConfirmDialog` | AlertDialog | 덮어쓰기, 삭제, 타이틀 복귀 확인 |
| `NextIndicator` | Button | 다음 대사 진행, 명확한 접근성 이름 |

Button은 `variant`를 확장하거나 전용 래퍼에서 `cn()`으로 스타일을 정의한다. JSX마다 색상과 테두리를 반복 작성하지 않는다.

### 6.1 버튼 상태

| 종류 | 기본 | Hover / Focus | Active / Selected | Disabled |
| --- | --- | --- | --- | --- |
| 상단 기능 | 한지, 먹색 글자, 얇은 외곽선 | 어두운 한지 + 포커스 링 | 연지색 표시 + `aria-pressed` | 흐린 먹색, 입력 불가 |
| 일반 메뉴 | 한지 표면, 담금선 | `#E9DDC9` | 먹색 표면, 한지색 글자 | 명도 변화, 입력 불가 |
| 선택지 | 한지·창호 모서리, 먹색 글자 | 연지 붓터치, 밝은 글자 + 링 | 짧은 붓 효과와 선택 확정 | 연속 선택 차단 |
| 주요 확인 | 먹색 표면, 한지 글자 | 더 진한 먹색 | pressed 표현 | 상태 명시 |
| 위험 확인 | `#873D38`, 밝은 글자 | 더 진한 연지 | 처리 중 중복 실행 차단 | 상태 명시 |

아이콘: Lucide의 `BookOpen`, `Play`, `FastForward`, `Save`, `FolderOpen`, `Settings`, `ChevronDown`, `Volume2`, `X` 등. 기준 24px, 스트로크 1.5–2px. 아이콘 옆에 한글 라벨을 표시하며, 장식 아이콘은 읽기 대상에서 제외한다.

## 7. 화면별 정의

### 7.1 타이틀 화면

- 한옥 처마, 매화, 먼 산 등 기존 목업의 서정적인 배경. 좌측 여백 또는 중앙 좌측에 큰 붓글씨 타이틀.
- 타이틀 문구 예시: **그대와, 이 계절에**. 실제 게임명 확정 전 임시 텍스트다.
- 세로 메뉴: 이어서 하기 / 처음부터 / 불러오기 / 설정 / 게임 종료.
- 버튼 기준 너비 400px, 높이 60px, 간격 12px. 마지막 저장이 없는 경우 '이어서 하기' 비활성.
- 게임 종료는 데스크톱 실행 환경에서만 제공. 일반 웹에서는 숨기거나 타이틀로 돌아가기 기능으로 대체한다.

### 7.2 대화 화면

- 챕터 이름과 기능 메뉴는 상단, 대화창은 하단.
- 화자는 이름표, 대사는 밝은 패널, 장식은 주변부에 배치한다.
- 예시 화자: 도윤.
- 예시 대사: “……조금 더, 이대로 머물고 싶군요. 아직은 그대와 헤어지고 싶지 않습니다.”
- 화자가 없는 내레이션은 이름표를 숨기고 대사 영역을 유지한다.
- 타이핑 중 다음 입력은 현재 대사를 즉시 표시. 표시 완료 후 다음 입력이 다음 대사로 이동.
- 자동·넘기기는 현재 상태를 시각적으로 표시하고 선택지 또는 모달에서 정지한다.

### 7.3 선택지 화면

- 장면 위 중앙에 너비 720px, 높이 76px의 선택지 2–4개. 간격 16px.
- 뒤쪽 장면에 약 30–45% 어두운 오버레이를 사용하여 시선을 집중시킨다.
- 선택지 기본은 한지와 얇은 프레임. 활성은 연지색 붓터치, 한지색 텍스트.
- 선택지 예시: “조금 더 함께 걷자고 말한다.” / “말없이 그의 곁에 머문다.” / “이만 돌아가자고 말한다.”
- 호버되지 않은 선택지는 강조하지 않는다. 키보드 포커스 시 동일한 상태를 제공한다.
- 하나의 선택만 실행하며, 선택 확정 중 버튼을 잠근다. 일반 대사 진행은 차단한다.

### 7.4 저장 및 불러오기

- 한지 패널을 사용하는 모달. 1920 기준 약 1120×740px, 실제 뷰포트 안에서 스크롤 가능.
- 좌측 탭: 저장하기 / 불러오기. 작은 화면에서는 상단 탭으로 전환.
- 우측 슬롯 목록: 번호, 장면 썸네일(16:9), 챕터명, 저장 시각, 대사 일부.
- 빈 슬롯: 희미한 창호 패턴, “비어 있음”. 불러오기에서는 선택 불가.
- 저장 덮어쓰기 및 삭제는 AlertDialog로 확인한다.
- 저장 완료 메시지는 간결한 한글 텍스트로 표시한다.

### 7.5 설정

- 저장 화면과 같은 패널·프레임 규칙, 좌측 카테고리 / 우측 제어부.
- 카테고리: 기본 설정 / 음향 설정 / 텍스트 설정.
- 기본: 읽은 대사 넘기기, 선택지 확인창, 화면 모드(지원 시).
- 텍스트: 표시 속도, 자동 진행 대기, 글자 크기, 모션 감소.
- 음향: 전체 음량, 배경 음악, 효과음, 음성(있는 경우).
- Slider: 얇은 담금색 트랙 + 연지색 채움, thumb은 한지색 바탕과 연지색 테두리.
- Switch: OFF는 담금색 계열, ON은 어두운 연지색. 색 외에도 상태를 알 수 있게 한다.
- 모든 제어에 보이는 라벨, 키보드 조작과 값 표시를 제공한다.

### 7.6 대화 기록

- Dialog + ScrollArea, 한지 배경. 제목은 “대화 기록”.
- 이름은 굵은 명조체, 대사는 일반 명조체. 각 발화 사이 16–24px 간격.
- 가장 최근 기록으로 초기 스크롤. 기록에는 아직 읽지 않은 내용이 나타나지 않게 한다.
- 모달이 열린 동안 자동 진행과 게임 단축키를 중단한다. 닫으면 열기 버튼으로 포커스를 복귀시킨다.

## 8. 구현 예시 — DialogueBox

아래는 구조와 Tailwind 스타일링 예시다. 실제 프로젝트의 상태 모델 및 파일 구조에 맞게 연결한다. 타이핑 엔진이나 저장 로직까지 포함한 완성 코드가 아니다. 장면과 대화창 스타일은 별도 CSS 선택자 없이 React 컴포넌트의 `className`으로 작성한다.

```tsx
import { ChevronDown } from "lucide-react"
import { Button } from "@/components/ui/button"

const UI = "/assets/ui"

type DialogueBoxProps = {
  speaker?: string
  text: string
  ready: boolean
  onAdvance: () => void
}

export function DialogueBox({
  speaker, text, ready, onAdvance,
}: DialogueBoxProps) {
  return (
    <section
      className="absolute inset-x-stage-gutter-x bottom-stage-bottom z-30 isolate min-h-dialogue rounded-panel bg-hanji text-ink shadow-panel @max-game-compact/stage:min-h-dialogue-compact"
      aria-label="대화"
    >
      <div
        className="pointer-events-none absolute inset-0 z-0 select-none rounded-panel bg-[url('/assets/ui/textures/hanji.webp')] bg-repeat [background-size:var(--spacing-dialogue-paper-tile)] opacity-[var(--opacity-paper-texture)] mix-blend-multiply"
        aria-hidden="true"
      />
      <img
        className="pointer-events-none absolute left-1/2 top-1/2 z-10 size-watermark -translate-x-1/2 -translate-y-1/2 select-none object-contain opacity-[var(--opacity-watermark)] @max-game-compact/stage:h-auto @max-game-compact/stage:max-h-watermark-cap @max-game-compact/stage:w-watermark-compact"
        src={UI + "/ornaments/royal-dragon.svg"}
        alt=""
        aria-hidden="true"
      />
      <div
        className="pointer-events-none absolute inset-0 z-20 select-none border border-ornament before:absolute before:inset-frame-inner before:border before:border-ornament before:opacity-80 before:content-['']"
        aria-hidden="true"
      />
      {/* 실제 구현에서는 lattice-corner.svg 4개를 각 모서리에 배치한다. */}
      <img className="pointer-events-none absolute bottom-cloud-bottom left-cloud-left z-20 w-plum-width select-none opacity-[var(--opacity-cloud)] @max-game-compact/stage:opacity-[var(--opacity-ornament-compact)]"
        src={UI + "/ornaments/cloud-left.svg"}
        alt="" aria-hidden="true" />
      <img className="pointer-events-none absolute right-plum-right bottom-plum-bottom z-20 w-plum-width select-none opacity-[var(--opacity-plum)] @max-game-compact/stage:opacity-[var(--opacity-ornament-compact)]"
        src={UI + "/ornaments/plum-branch.png"}
        alt="" aria-hidden="true" />

      {speaker && (
        <div className="absolute -top-nameplate-overlap left-nameplate-left z-40 grid min-h-nameplate-height w-nameplate-width place-items-center px-nameplate-padding font-serif text-nameplate font-bold text-hanji @max-game-compact/stage:-top-nameplate-compact-overlap @max-game-compact/stage:min-h-nameplate-height-compact @max-game-compact/stage:w-nameplate-width-compact">
          <img className="pointer-events-none absolute inset-0 z-0 size-full select-none object-fill"
            src={UI + "/brushes/nameplate.png"}
            alt="" aria-hidden="true" />
          <img className="pointer-events-none absolute -left-flower-left -top-flower-top z-10 w-flower-width select-none"
            src={UI + "/ornaments/plum-flower.png"}
            alt="" aria-hidden="true" />
          <span className="relative z-20">{speaker}</span>
        </div>
      )}

      <div className="relative z-20 px-dialogue-copy-x pt-dialogue-copy-top pb-dialogue-copy-bottom @max-game-compact/stage:px-dialogue-copy-x-compact @max-game-compact/stage:pt-dialogue-copy-top-compact @max-game-compact/stage:pb-dialogue-copy-bottom-compact">
        <p className="relative z-30 m-0 font-serif text-dialogue font-normal tracking-dialogue whitespace-pre-wrap break-keep wrap-anywhere">
          {text}
        </p>
      </div>

      <Button
        type="button"
        variant="ghost"
        className="absolute right-next-right bottom-next-bottom z-30 flex size-11 items-center justify-center text-accent @max-game-compact/stage:right-3 @max-game-compact/stage:bottom-1"
        onClick={onAdvance}
        aria-label={ready ? "다음 대사" : "대사 전체 표시"}
      >
        <ChevronDown className="size-next-icon @max-game-compact/stage:size-5" aria-hidden="true" />
      </Button>
    </section>
  )
}
```

```tsx
import type { ReactNode } from "react"

export function GameStage({ children }: { children: ReactNode }) {
  return (
    <main className="relative mx-auto aspect-video w-stage @container/stage isolate overflow-hidden bg-scene-backdrop">
      {children}
    </main>
  )
}
```

`GameStage`는 크기 기준이 되는 `stage` 컨테이너를 제공한다. 구현 시 Tailwind 클래스와 실제 한지·프레임 에셋을 함께 검수한다. 모서리 4종, 이름표의 가로 길이, 다음 버튼과 대사의 겹침을 확인하고 긴 화자명과 큰 글자 설정에서 레이아웃을 조정한다. 에셋이 누락된 개발 환경에서는 단색 fallback을 사용하되 배포 전에 교체한다.

## 9. 반응형 및 입력

- PC 기본: 1920×1080 레이아웃. 1280×720 및 1366×768에서 일관된 축소.
- 데스크톱의 비율이 16:9가 아니면 장면 밖을 먹색 여백으로 처리한다. 캐릭터와 배경을 강제로 늘리지 않는다.
- 960px 이하 장면: 대사 글자 최소 20px, 장식 축소, 버튼 히트 영역 최소 44×44 CSS px. 위 Tailwind 반응형 클래스의 작은 화면 규칙을 적용한다.
- 세로형 모바일을 지원할 경우 게임 스테이지를 세로 viewport에 맞게 재구성한다. 상단 메뉴를 한글 라벨이 있는 메뉴 버튼으로 묶고, 하단 대화창은 화면 높이에 맞춰 늘린다. safe-area를 반영한다.
- 좁은 가로 화면에서 대사가 넘치면 페이지 분할 또는 본문 영역 확장을 적용한다. 다음 버튼 영역은 본문과 겹치지 않도록 별도 행으로 재배치할 수 있다.
- 모달은 아트보드 확대·축소를 상속하지 않도록 portal로 렌더링하고 실제 viewport 기준으로 `max-height`와 스크롤을 설정한다.

| 입력 | 동작 |
| --- | --- |
| 클릭 / 탭 | 지정된 대화 진행 영역에서 대사 전체 표시 또는 다음 페이지 |
| Space / Enter | 선택지·모달·입력 필드가 없고 일반 대화 상태일 때 진행 |
| Tab / Shift+Tab | 조작 요소 순차 탐색 |
| Enter / Space | 현재 포커스된 버튼의 기본 활성화 |
| Esc | 최상위 모달 닫기. 모달이 없으면 일시정지 메뉴 |
| 화살표 | 슬라이더·라디오 등 해당 shadcn 프리미티브의 기본 조작 |

전역 키 핸들러는 `event.defaultPrevented`, modifier, 입력 요소 및 포커스된 버튼을 확인한다. 버튼 자체의 키보드 활성화와 대사 진행이 중복 실행되지 않도록 한다.

## 10. 애니메이션

| 효과 | 시간 | 구현 |
| --- | --- | --- |
| 버튼 hover/focus | 140–180ms | 색상·불투명도, 필요 시 붓 마스크 |
| 선택지 등장 | 220–320ms | opacity + 4–8px 이동 |
| 대사 타이핑 | 기본 35ms/글자 | 사용자 속도 설정, 즉시 완료 가능 |
| 다음 표시 | 1200ms 주기 | 아주 약한 상하 이동 또는 opacity |
| 모달 등장 | 180–240ms | fade + 미세한 이동 |
| 먹 번짐 전환 | 450–650ms | 사전 제작한 알파 시퀀스 또는 threshold 셰이더 |
| 로맨스 꽃잎 | 장면별 선택 | 소수의 가벼운 2D 파티클 |

정적 흑백 PNG에 CSS mask를 적용하는 것만으로는 자연스러운 먹 번짐이 생기지 않는다. 단순 reveal의 경우 mask의 위치/크기를 애니메이션하고, 실제 확산을 표현하려면 단계별 알파 프레임이나 셰이더 기반 threshold를 사용한다.

`prefers-reduced-motion: reduce` 또는 게임 내 모션 감소가 켜졌다면 비필수 파티클, 반복 이동, 먹 번짐을 끄고 짧은 페이드로 대체한다. 타이핑은 즉시 표시 설정을 지원한다.

## 11. 접근성·성능

- WCAG AA 기준: 일반 텍스트 4.5:1, 큰 텍스트 3:1, 조작 요소의 경계와 상태 표시 3:1 목표. 실제 질감과 장식이 합성된 상태에서 검증한다.
- 텍스트 크기 130% 및 키보드만으로 모든 핵심 화면을 조작할 수 있어야 한다.
- 타이핑 효과는 스크린리더에 글자 단위로 알리지 않는다. 완성 대사를 별도 `aria-live="polite"` 영역에 한 번만 업데이트한다.
- 모달의 accessible title과 description, 포커스 트랩, 닫기 후 포커스 복귀를 보존한다.
- 자동 진행, 넘기기, 선택 상태는 색상만으로 전달하지 않는다. 아이콘·라벨·`aria-pressed` 등으로 구분한다.
- 핵심 UI 에셋은 진입 시 미리 불러온다. 장면 배경·캐릭터는 다음 장면 위주로 프리로드한다.
- 대형 사진은 WebP/AVIF, 붓과 매화는 투명 PNG 또는 무손실 WebP, 단순 문양은 SVG 우선.
- 애니메이션은 가능한 한 opacity/transform 위주로 구현한다. 대형 blur, 전체 화면 필터, 프레임마다 새 텍스처 생성은 피한다.

## 12. 권장 파일 구조

```text
DESIGN.md
ASSET_LICENSES.md
public/
  assets/
    ui/
      textures/
      brushes/
      frames/
      ornaments/
      icons/
      fonts/
    scenes/
    characters/
src/
  components/
    ui/                     # shadcn primitive
    game/
      GameStage.tsx
      HanjiPanel.tsx
      RoyalWatermark.tsx
      BrushNameplate.tsx
      DialogueBox.tsx
      QuickMenu.tsx
      ChoiceList.tsx
      TitleMenu.tsx
      SaveLoadDialog.tsx
      HistoryDialog.tsx
      SettingsDialog.tsx
      ConfirmDialog.tsx
  styles/
    globals.css             # shadcn semantic tokens and Tailwind v4 theme
  lib/
    game/
      dialogue.ts
      save.ts
      settings.ts
```

## 13. 구현 순서 및 완료 기준

### P0 — 대화 화면

- [ ] shadcn 테마 토큰과 한글 폰트 설정.
- [ ] 한지, 창호 모서리, 검은 붓터치, 운문, 매화, 오조룡보 에셋 제작 및 라이선스 기록.
- [ ] GameStage, HanjiPanel, DialogueBox, BrushNameplate, RoyalWatermark 구현.
- [ ] 1920×1080 레퍼런스와 대화창 위치, 색상, 이름표 형태, 문양 밀도 비교.
- [ ] 중앙 용보가 실제 국왕 오조룡보에 기반하며 대사를 방해하지 않는지 확인.
- [ ] 한국어 대사 교체, 1–3줄, 긴 이름, 내레이션, 다음 대사 입력 테스트.

### P1 — 전체 게임 UI

- [ ] 상단 기능 버튼 및 활성/비활성 상태.
- [ ] 선택지, 타이틀, 저장/불러오기, 설정, 대화 기록.
- [ ] 저장 덮어쓰기 및 삭제 확인.
- [ ] 공통 컴포넌트 재사용. 화면별로 한지 색상과 외곽선을 임의 변경하지 않음.

### P2 — 품질 검증

- [ ] 타이핑, 자동 진행, 넘기기, 선택지 확정, 먹 번짐 적용.
- [ ] 1920×1080 / 1366×768 / 1280×720 / 작은 화면에서 스크린샷 비교.
- [ ] 글자 크기 130%, 키보드, 모달 포커스, 대비, 모션 감소 검증.
- [ ] 에셋 누락, 로딩 중 오류, 긴 텍스트, 빈 저장 슬롯 테스트.
- [ ] 배경과 캐릭터가 UI에 가려지는 구도 및 장면별 가독성 검수.
- [ ] 화면 전환과 모달에서 대사 진행 입력이 중복 실행되지 않는지 검증.
- [ ] 상업 이용·수정 가능 여부 및 크레딧 최종 확인.

## 14. 참고 자료와 전제

- [shadcn/ui Theming](https://ui.shadcn.com/docs/theming)
- [shadcn/ui Tailwind v4](https://ui.shadcn.com/docs/tailwind-v4)
- [shadcn/ui components.json](https://ui.shadcn.com/docs/components-json)
- [shadcn/ui Dialog](https://ui.shadcn.com/docs/components/base/dialog)
- [Lucide Icons](https://lucide.dev/)
- [문화포털](https://www.culture.go.kr/)
- [공공누리](https://www.kogl.or.kr/)

**전제 및 제한:** 실제 프로젝트 저장소와 에셋 원본은 제공되지 않았으므로 React/TypeScript, Tailwind v4, PC 16:9를 기준으로 설계했다. 구체 좌표·폰트 크기·애니메이션 수치는 목업의 비례를 재현하기 위한 설계안이지 원본에서 추출한 정확한 수치가 아니다. 코드 예시는 통합 및 브라우저 렌더링 테스트를 거치지 않았고, 이 문서에는 실제 에셋 파일이 포함되지 않는다. 오조룡보 원본을 선정하고 라이선스를 검증한 후 최종 디자인에 적용해야 한다.
