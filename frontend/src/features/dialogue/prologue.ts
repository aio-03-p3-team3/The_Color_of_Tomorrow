import { narrationPages } from './pages';

type Speaker = '율' | '진영' | '서윤';
type SceneId = 'palace' | 'classroom';

export interface DialogueLine {
  scene: SceneId;
  speaker?: Speaker;
  text: string;
  /** Show an input on this line; the player cannot advance until it is filled. */
  input?: 'name';
}

export interface SceneArt {
  /** Requested background id; resolved against catalog.json by resolveBackground. */
  background: string;
  portraits: readonly { speaker: Speaker; path: string }[];
}

export const prologueTitle = '이름 하나를 더 만들다';
export const prologueDate = '12월 1일';

// Opening scene from the 설정집 (캐릭터·세계관 설정집, 첫 장면).
const authoredLines: readonly DialogueLine[] = [
  { scene: 'palace', text: '12월 1일 07:10, 서림궁 서쪽 집무실.' },
  { scene: 'palace', speaker: '진영', text: '전하, 오늘은 혼담이 두 건입니다.' },
  { scene: 'palace', speaker: '율', text: '어제 세 건이었잖아. 한 집은 나한테 흥미를 잃었나?' },
  { scene: 'palace', speaker: '진영', text: '한 집은 본인이 직접 거절하고 싶답니다.' },
  { scene: 'palace', speaker: '율', text: '그분하고는 얘기가 좀 통하겠는데.' },
  {
    scene: 'palace',
    speaker: '진영',
    text: '그렇게 말씀하실 줄 알고 만나실 자리도 잡아 뒀습니다.',
  },
  { scene: 'palace', speaker: '율', text: '……취소해. 내가 졌어.' },
  {
    scene: 'palace',
    text: '이름을 입력하세요. 이 이름은 수업 중 다른 수강생에게 표시됩니다.',
    input: 'name',
  },
  {
    scene: 'palace',
    text: '황태자로 태어나 처음으로, 이율은 남이 정해 주지 않은 이름을 직접 골랐다.',
  },
  {
    scene: 'classroom',
    text: '09:58, SK엔코아 신대방 교육관 402호. 첫 수업 전, 실습 명단에 이름을 올리는 시간이다.',
  },
  {
    scene: 'classroom',
    text: '율은 노트북으로 신청 버튼을 눌렀지만, 화면은 ‘신청 결과를 확인하고 있습니다’에서 멈춰 있다. 율은 버튼을 한 번 더 눌렀다.',
  },
  { scene: 'classroom', speaker: '서윤', text: '어, 잠깐만요. 지금 한 번 더 누르셨어요?' },
  { scene: 'classroom', speaker: '율', text: '네. 대답이 없길래요.' },
  {
    scene: 'classroom',
    speaker: '서윤',
    text: '그럼 실습 명단에 {가명} 님이 두 번 올라갔어요. 첫 신청도 들어갔던 거예요.',
  },
  {
    scene: 'classroom',
    text: '응답이 늦었을 뿐, 첫 신청은 이미 처리되어 있었다. 명단에는 같은 이름이 두 줄 나란히 떠 있다.',
  },
  { scene: 'classroom', speaker: '서윤', text: '어느 쪽을 지워 드릴까요?' },
  { scene: 'classroom', speaker: '율', text: '……늦게 온 쪽으로 부탁합니다.' },
];

// Narration is read one sentence per page; spoken lines and inputs stay whole.
export const prologueLines: readonly DialogueLine[] = authoredLines.flatMap((line) =>
  line.speaker || line.input
    ? [line]
    : narrationPages(line.text).map((text) => ({ ...line, text })),
);

export const sceneArt: Record<SceneId, SceneArt> = {
  palace: {
    background: 'palace_office_morning',
    portraits: [
      { speaker: '율', path: 'characters/prince/date/smile.png' },
      { speaker: '진영', path: 'characters/jinyoung/default/reporting.webp' },
    ],
  },
  classroom: {
    background: 'classroom_day',
    portraits: [
      { speaker: '율', path: 'characters/prince/smart_casual/neutral.png' },
      { speaker: '서윤', path: 'characters/heroine_a/default/neutral.png' },
    ],
  },
};

export function assetUrl(path: string) {
  return `${import.meta.env.BASE_URL}assets/${path}`;
}
