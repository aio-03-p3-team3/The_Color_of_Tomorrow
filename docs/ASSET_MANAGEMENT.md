# 에셋 관리 구조

배경, 캐릭터 이미지, 배경 음악(BGM)은 `frontend/public/assets/`에 두고, `catalog.json`에 게임에서 사용하는 ID와 파일 경로를 등록한다.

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
└── music/
    └── romantic_piano.mp3
```

| 종류 | 경로 규칙 |
| --- | --- |
| 배경 | `backgrounds/<location>/<time>/<weather>/<background_id>.webp` |
| 캐릭터 | `characters/<character_id>/<outfit>/<expression>.webp` |
| 배경 음악 | `music/<bgm_id>.mp3` |

캐릭터 이미지는 의상과 표정 조합마다 투명 WebP 한 장으로 저장한다. 예를 들어 평상복 차림으로 웃는 A는 `characters/heroine_a/default/smile.webp`에 저장한다.

## 카탈로그 형식

```json
{
  "backgrounds": {
    "cafe_023": {
      "location": "cafe",
      "time": "evening",
      "weather": "snow",
      "description": "창밖으로 눈이 내리고, 창가 테이블에 따뜻한 조명이 비치는 저녁 카페.",
      "season": "winter",
      "mood": ["warm", "romantic"],
      "path": "backgrounds/cafe/evening/snow/cafe_023.webp"
    }
  },
  "characters": {
    "heroine_a": {
      "outfits": {
        "default": {
          "neutral": "characters/heroine_a/default/neutral.webp",
          "smile": "characters/heroine_a/default/smile.webp"
        },
        "date": {
          "neutral": "characters/heroine_a/date/neutral.webp"
        }
      }
    }
  },
  "music": {
    "romantic_piano": {
      "title": "눈 내리는 저녁",
      "mood": ["warm", "romantic"],
      "loop": true,
      "path": "music/romantic_piano.mp3"
    }
  }
}
```

### 배경

`backgrounds`의 키는 게임에서 참조하는 배경 ID다. 장소, 시간대, 날씨 필드의 값은 경로의 폴더 이름과 일치해야 한다.

| 필드 | 필수 | 값 |
| --- | --- | --- |
| `location` | 예 | 장소 ID. 예를 들어 `cafe` |
| `time` | 예 | `morning`, `day`, `evening`, `night` |
| `weather` | 예 | `clear`, `cloudy`, `rain`, `snow` |
| `description` | 예 | 이미지에 보이는 공간, 조명, 주요 사물을 한두 문장으로 설명한 문자열 |
| `path` | 예 | `assets/` 기준 이미지 상대 경로 |
| `season` | 아니요 | 계절 ID. 예를 들어 `winter` |
| `mood` | 아니요 | 분위기 태그 배열. 예를 들어 `["warm", "romantic"]` |

### 캐릭터

`characters`의 키에는 기존 `character_id`를 사용한다. `outfits`에는 평상복 `default`와 데이트 의상 `date`를 등록하고, 각 의상 아래에 표정 ID와 이미지 경로를 기록한다. 두 의상 모두 중립 표정인 `neutral` 이미지가 필요하다.

장면에서 의상을 정하고, 발화의 `expression`으로 그 의상의 표정 이미지를 고른다. 장면에 의상 지정이 없으면 `default`를 사용한다. 요청한 표정이 해당 의상에 없으면 같은 의상의 `neutral`을 사용한다. 예를 들어 A가 데이트 의상으로 등장하는 장면에서 `smile` 이미지가 없다면 `characters/heroine_a/date/neutral.webp`를 표시한다.

### 배경 음악

`music`의 키는 장면에서 참조하는 `bgm_id`이며, 확장자를 뺀 파일명과 일치해야 한다. 여러 장면에서 같은 곡을 사용할 때는 같은 `bgm_id`를 참조한다.

| 필드 | 필수 | 값 |
| --- | --- | --- |
| `title` | 예 | 곡 이름 |
| `mood` | 예 | 장면과 음악을 연결하는 분위기 태그 배열 |
| `loop` | 예 | 반복 재생이면 `true`, 한 번만 재생하면 `false` |
| `path` | 예 | `assets/` 기준 MP3 상대 경로 |

## 게임에서 참조하기

카탈로그의 모든 파일 경로는 `assets/`를 기준으로 한 상대 경로다. 브라우저에서 읽을 때 경로 앞에 `/assets/`를 붙인다. 배경 ID `cafe_023`은 `/assets/backgrounds/cafe/evening/snow/cafe_023.webp`, BGM ID `romantic_piano`는 `/assets/music/romantic_piano.mp3`로 불러온다.
