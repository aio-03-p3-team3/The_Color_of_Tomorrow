# 에셋 관리 구조

배경, 캐릭터 이미지, 이벤트 CG, 배경 음악(BGM)은 `frontend/public/assets/`에 두고, `catalog.json`에 ID와 파일 경로를 등록한다.

## 폴더 구조

```text
frontend/public/assets/
├── catalog.json
├── backgrounds/
│   └── cafe/
│       └── evening/
│           └── snow/
│               └── cafe_023.webp
├── characters/
│   └── heroine_a/
│       ├── default/
│       │   ├── neutral.webp
│       │   └── smile.webp
│       └── date/
│           └── neutral.webp
├── cg/
│   └── gym_training/
│       └── bench_press.png
└── music/
    └── romantic_piano.mp3
```

| 종류 | 경로 규칙 |
| --- | --- |
| 배경 | `backgrounds/<location>/<time>/<weather>/<background_id>.webp` |
| 캐릭터 | `characters/<character_id>/<outfit>/<expression>.webp` |
| 이벤트 CG | `cg/<scene_group>/<file_name>.png` |
| 배경 음악 | `music/<bgm_id>.mp3` |

캐릭터 이미지는 의상과 표정 조합마다 투명 WebP 한 장으로 저장한다. 예를 들어 평상복 차림으로 웃는 A는 `characters/heroine_a/default/smile.webp`에 저장한다.

## 카탈로그 형식

카탈로그의 `background`, `character`, `event_cg`, `music`은 각각 에셋 목록을 담는 배열이다. 각 항목에 ID를 필드로 기록하고, 등록할 에셋이 없는 종류는 빈 배열(`[]`)로 둔다. 같은 배열 안에서 ID는 고유해야 한다. `event_cg`는 배경과 인물이 함께 그려진 한 장짜리 장면 이미지이며, 현재는 에셋 등록용이다.

```json
{
  "background": [
    {
      "background_id": "cafe_023",
      "location": "cafe",
      "time": "evening",
      "weather": "snow",
      "description": "창밖으로 눈이 내리고, 창가 테이블에 따뜻한 조명이 비치는 저녁 카페.",
      "season": "winter",
      "mood": ["warm", "romantic"],
      "path": "backgrounds/cafe/evening/snow/cafe_023.webp"
    }
  ],
  "character": [
    {
      "character_id": "heroine_a",
      "outfits": [
        {
          "outfit": "default",
          "expressions": [
            {
              "expression": "neutral",
              "path": "characters/heroine_a/default/neutral.webp"
            },
            {
              "expression": "smile",
              "path": "characters/heroine_a/default/smile.webp"
            }
          ]
        },
        {
          "outfit": "date",
          "expressions": [
            {
              "expression": "neutral",
              "path": "characters/heroine_a/date/neutral.webp"
            }
          ]
        }
      ]
    }
  ],
  "event_cg": [
    {
      "cg_id": "gym_bench_press",
      "character_id": "prince",
      "outfit": "under_armour",
      "path": "cg/gym_training/bench_press.png"
    }
  ],
  "music": [
    {
      "bgm_id": "romantic_piano",
      "title": "눈 내리는 저녁",
      "mood": ["warm", "romantic"],
      "loop": true,
      "path": "music/romantic_piano.mp3"
    }
  ]
}
```

### 배경

게임은 `background` 배열에서 `background_id`가 일치하는 배경을 찾는다. 장소, 시간대, 날씨 필드의 값은 경로의 폴더 이름과 일치해야 한다.

| 필드 | 필수 | 값 |
| --- | --- | --- |
| `background_id` | 예 | 배경 ID. 확장자를 뺀 파일명과 일치 |
| `location` | 예 | 장소 ID. 예를 들어 `cafe` |
| `time` | 예 | `morning`, `day`, `evening`, `night` |
| `weather` | 예 | `clear`, `cloudy`, `rain`, `snow` |
| `description` | 예 | 이미지에 보이는 공간, 조명, 주요 사물을 한두 문장으로 설명한 문자열 |
| `path` | 예 | `assets/` 기준 이미지 상대 경로 |
| `season` | 아니요 | 계절 ID. 예를 들어 `winter` |
| `mood` | 아니요 | 분위기 태그 배열. 예를 들어 `["warm", "romantic"]` |

### 캐릭터

`character` 배열의 각 항목은 기존 `character_id`와 `outfits` 배열을 갖는다. `outfits`에는 보유한 의상만 등록한다. 현재 서윤·도희는 평상복(`default`)과 데이트 의상(`date`), 달리는 겨울 외투(`default`)와 운동복(`sportswear`)을 갖는다. 의상마다 `expressions` 배열에 표정 ID(`expression`)와 이미지 경로(`path`)를 담고, 같은 의상 안에서 표정 ID를 중복 등록하지 않는다. 가능하면 `neutral`을 포함한다. 달리의 운동복처럼 중립 표정 이미지가 없으면 해당 의상의 첫 이미지를 대신 표시한다.

장면에서 의상을 정하고, 발화의 `expression`으로 그 의상의 표정 이미지를 고른다. 장면에 의상 지정이 없으면 `default`를 사용한다. 요청한 표정이 해당 의상에 없으면 같은 의상의 `neutral`을 사용한다. 예를 들어 A가 데이트 의상으로 등장하는 장면에서 `smile` 이미지가 없다면 `characters/heroine_a/date/neutral.webp`를 표시한다.

### 배경 음악

게임은 `music` 배열에서 장면의 `bgm_id`와 일치하는 곡을 찾는다. 여러 장면에서 같은 곡을 사용할 때는 같은 `bgm_id`를 참조한다.

| 필드 | 필수 | 값 |
| --- | --- | --- |
| `bgm_id` | 예 | 배경 음악 ID. 확장자를 뺀 파일명과 일치 |
| `title` | 예 | 곡 이름 |
| `mood` | 예 | 장면과 음악을 연결하는 분위기 태그 배열 |
| `loop` | 예 | 반복 재생이면 `true`, 한 번만 재생하면 `false` |
| `path` | 예 | `assets/` 기준 MP3 상대 경로 |

## 게임에서 참조하기

카탈로그의 모든 파일 경로는 `assets/`를 기준으로 한 상대 경로다. 브라우저에서 읽을 때 경로 앞에 `/assets/`를 붙인다. 배경 ID `cafe_023`은 `/assets/backgrounds/cafe/evening/snow/cafe_023.webp`, BGM ID `romantic_piano`는 `/assets/music/romantic_piano.mp3`로 불러온다.
