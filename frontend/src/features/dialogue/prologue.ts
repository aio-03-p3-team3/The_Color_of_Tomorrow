type Speaker = 'A' | 'B' | 'C' | '황태자';

export interface DialogueLine {
  speaker?: Speaker;
  text: string;
}

// First exchange from docs/scenarios/prologue.md.
export const prologueLines: readonly DialogueLine[] = [
  { text: '궁 담장을 따라 크리스마스 등불을 거는 사람들 위로 첫눈이 내렸다.' },
  { text: '처마 밑에서 손에 입김을 불다가, 아직 불이 켜진 카페의 문을 밀었다.' },
  { text: '문 위의 방울이 울렸다. 창가에 앉은 세 사람이 거의 동시에 돌아보았다.' },
  { speaker: 'B', text: '어서 오세요, 손님. 빈자리는 여기 하나뿐인데요.' },
  { speaker: '황태자', text: '손님이라고 불러 준 건 네가 처음이네.' },
  { speaker: 'B', text: '따뜻한 차를 한 잔 사시면 두 번째도 불러 드릴게요.' },
  { speaker: 'A', text: '전하, 앉으세요. 코트를 들고 계시면 눈 녹은 물이 소매 안으로 들어가요.' },
  { text: 'A가 제 옆 의자를 당겼다. 의자 등받이에는 마른 수건이 접혀 있었다.' },
  { speaker: 'C', text: '모자에도 있어요.' },
  { speaker: '황태자', text: '어디?' },
  { speaker: 'C', text: '왼쪽이요. 조금만 가만히 계세요.' },
  { text: 'C가 내 모자 끝에 걸린 눈을 털었다. 눈송이 하나가 식탁에 떨어져 곧장 물방울이 됐다.' },
];

export const cafeArt = {
  background: 'backgrounds/cafe/evening/snow/cafe_023.webp',
  portraits: [
    { speaker: 'A', path: 'characters/heroine_a/date/neutral.png' },
    { speaker: 'B', path: 'characters/heroine_b/date/neutral.png' },
    { speaker: 'C', path: 'characters/heroine_c/default/neutral_03.png' },
  ],
} as const;

export function assetUrl(path: string) {
  return `${import.meta.env.BASE_URL}assets/${path}`;
}
