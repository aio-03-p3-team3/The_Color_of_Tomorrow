import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { SessionView } from '../src/api/client';
import { displaySecretaryName, portraitPath } from '../src/features/game/cast';
import { GameScreen } from '../src/features/game/GameScreen';

afterEach(cleanup);

function beat(
  revision: number,
  line: Partial<SessionView['scene']['lines'][number]>,
  extra: Partial<SessionView['scene']> = {},
  status: SessionView['status'] = 'reading',
): SessionView {
  return {
    id: 'session',
    revision,
    scenario_id: 'scenario',
    status,
    scene: {
      id: 'classroom_first_signup',
      date: '12-01',
      title: '402호의 두 번째 신청',
      lines: [{ text: '', speaker_id: null, expression: null, ...line }],
      choices: [],
      background_id: 'classroom_day',
      bgm_id: null,
      character_expressions: {},
      cast: ['heroine_a'],
      ...extra,
    },
    ending: null,
  };
}

it('plays server beats, saves the name, fills it in, and submits a choice', async () => {
  const views = [
    beat(1, { text: '그럼 실습 명단에 {가명} 님이 두 명인데요.', speaker_id: 'heroine_a' }),
    beat(
      2,
      { text: '어떻게 할까?' },
      {
        choices: [
          { id: 'a', label: '같이 걷는다.' },
          { id: 'b', label: '내기를 건다.', line: '그럼 내기할래?' },
          { id: 'c', label: '먼저 나간다.' },
        ],
      },
      'awaiting_choice',
    ),
  ];
  const actions = {
    advance: vi.fn(async () => views.shift() as SessionView),
    choose: vi.fn(async () => beat(3, { text: '좋아요.', speaker_id: 'heroine_c' })),
    saveName: vi.fn(async (name: string) => name),
    save: vi.fn(async () => ({})),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      initialView={beat(0, { text: '이름을 입력하세요.', input: 'name' })}
      actions={actions}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  expect(screen.getByRole('heading', { name: '402호의 두 번째 신청' })).toBeTruthy();
  fireEvent.change(screen.getByLabelText('궁 밖에서 쓸 이름'), { target: { value: '하준' } });
  fireEvent.submit(screen.getByLabelText('궁 밖에서 쓸 이름'));
  await waitFor(() => expect(screen.getAllByRole('status')[0].textContent).toContain('하준 님'));
  expect(actions.saveName).toHaveBeenCalledWith('하준');
  expect(screen.getAllByRole('status')[0].textContent).toContain('서윤');

  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  const choice = await screen.findByRole('button', { name: '내기를 건다.' });
  fireEvent.click(choice);
  await waitFor(() => expect(actions.choose).toHaveBeenCalledWith(2, 'b'));
  // The chosen line is shown once more as 율's line, then the reply follows.
  expect(screen.getAllByRole('status')[0].textContent).toContain('하준, 그럼 내기할래?');
  await waitFor(() =>
    expect(screen.getByRole('button', { name: '다음 대사' })).toHaveProperty('disabled', false),
  );
  expect(actions.advance).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  await waitFor(() => expect(screen.getAllByRole('status')[0].textContent).toContain('좋아요.'));
  expect(actions.advance).toHaveBeenCalledTimes(2);

  fireEvent.click(screen.getByRole('button', { name: '저장' }));
  await waitFor(() => expect(actions.save).toHaveBeenCalledWith(3));
  expect(await screen.findByText(/저장했어요/)).toBeTruthy();
});

it('continues with the alias saved before', () => {
  render(
    <GameScreen
      initialView={beat(5, {
        text: '그럼 실습 명단에 {가명} 님이 두 명인데요.',
        speaker_id: 'heroine_a',
      })}
      initialPlayerName="하준"
      actions={{
        advance: vi.fn(),
        choose: vi.fn(),
        saveName: vi.fn(),
        save: vi.fn(),
        chat: vi.fn(),
      }}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  expect(screen.getAllByRole('status')[0].textContent).toContain('하준 님');
});

it('explains a server error instead of freezing', async () => {
  const actions = {
    advance: vi.fn(async () => {
      throw new Error('현재 생성 대화 구간을 진행할 수 없습니다.');
    }),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      initialView={beat(0, { text: '12월 2일 저녁.' })}
      actions={actions}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  expect((await screen.findByRole('alert')).textContent).toContain('생성 대화');
});

it('finds portraits by expression and falls back to a registered image', () => {
  expect(portraitPath('heroine_a', 'smile')).toBe('characters/heroine_a/default/smile.png');
  expect(portraitPath('heroine_c', 'unknown')).toBe('characters/heroine_c/default/neutral.png');
  expect(portraitPath('minjae', 'reporting')).toBe('characters/jinyoung/default/reporting.webp');
  expect(portraitPath('minjae', 'working')).toBe('characters/jinyoung/default/working.webp');
});

it('renames the secretary in lines from older published sessions', () => {
  expect(displaySecretaryName('민재와 일정 조율 후 민재 씨가 왔다.')).toBe(
    '진영과 일정 조율 후 진영 씨가 왔다.',
  );
});

it('shows 진영 reporting in the palace scene', () => {
  const { container } = render(
    <GameScreen
      initialView={beat(
        1,
        { text: '전하, 오늘 일정 보고드립니다.', speaker_id: 'minjae' },
        {
          id: 'palace_briefing',
          cast: ['minjae'],
          background_id: 'palace_office_morning',
        },
      )}
      actions={{
        advance: vi.fn(),
        choose: vi.fn(),
        saveName: vi.fn(),
        save: vi.fn(),
        chat: vi.fn(),
      }}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  expect(screen.getAllByRole('status')[0].textContent).toContain('진영');
  expect(
    container.querySelector('img[src$="characters/jinyoung/default/reporting.webp"]'),
  ).toBeTruthy();
});

it("keeps 진영's pose while 율 speaks and changes it only when the scenario does", () => {
  const palace = {
    id: 'palace_briefing',
    cast: ['minjae'],
    background_id: 'palace_office_morning',
  };
  const pose = (view: SessionView) => {
    const { container, unmount } = render(
      <GameScreen
        initialView={view}
        actions={{
          advance: vi.fn(),
          choose: vi.fn(),
          saveName: vi.fn(),
          save: vi.fn(),
          chat: vi.fn(),
        }}
        onReturn={() => {}}
        animateText={false}
      />,
    );
    const src = container.querySelector('img[src*="jinyoung"]')?.getAttribute('src');
    unmount();
    return src;
  };
  expect(pose(beat(2, { text: '어제 세 건이었잖아.', speaker_id: 'player' }, palace))).toMatch(
    /reporting\.webp$/,
  );
  expect(
    pose(
      beat(
        3,
        { text: '수강생 표시명은 직접 정하셔야 합니다.', speaker_id: 'minjae' },
        { ...palace, character_expressions: { minjae: 'working' } },
      ),
    ),
  ).toMatch(/working\.webp$/);
});

it("lets the player type 율's line straight into the dialogue box", async () => {
  const actions = {
    advance: vi.fn(),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(async () =>
      beat(8, { text: '정확하네요. {가명} 씨, 합격.', speaker_id: 'heroine_b' }),
    ),
  };
  render(
    <GameScreen
      initialView={beat(
        7,
        { text: '도희가 오늘 배운 것을 말해 보라고 한다.', speaker_id: 'player', input: 'chat' },
        { cast: ['player', 'heroine_b'] },
        'awaiting_choice',
      )}
      initialPlayerName="하준"
      actions={actions}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  expect(screen.getByRole('button', { name: '다음 대사' })).toHaveProperty('disabled', true);
  const box = screen.getByRole('textbox', { name: /율의 대사 입력/ });
  fireEvent.change(box, { target: { value: '  응답이 없으면   먼저 확인할게요. ' } });
  fireEvent.keyDown(box, { key: 'Enter' });
  await waitFor(() =>
    expect(actions.chat).toHaveBeenCalledWith(7, '응답이 없으면 먼저 확인할게요.'),
  );
  // The typed line is shown as 율's line first; the reply comes on the next press.
  expect(screen.getAllByRole('status')[0].textContent).toContain(
    '하준, 응답이 없으면 먼저 확인할게요.',
  );
  await waitFor(() =>
    expect(screen.getByRole('button', { name: '다음 대사' })).toHaveProperty('disabled', false),
  );
  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  await waitFor(() =>
    expect(screen.getAllByRole('status')[0].textContent).toContain('하준 씨, 합격'),
  );
});

it('reads the next line with Space even when focus left the stage', async () => {
  const actions = {
    advance: vi.fn(async () => beat(2, { text: '두 번째 대사.', speaker_id: 'heroine_a' })),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(async () => ({})),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      initialView={beat(1, { text: '첫 대사.', speaker_id: 'heroine_a' })}
      initialPlayerName="하준"
      actions={actions}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  // Focus on a menu button that was clicked earlier: Space reads on, it does not save again.
  const saveButton = screen.getByRole('button', { name: '저장' });
  saveButton.focus();
  fireEvent.keyDown(saveButton, { key: ' ' });
  await waitFor(() => expect(actions.advance).toHaveBeenCalledWith(1));
  expect(actions.save).not.toHaveBeenCalled();

  // Focus on the page body, as after a choice button disappears.
  fireEvent.keyDown(document.body, { key: ' ' });
  await waitFor(() => expect(actions.advance).toHaveBeenCalledWith(2));
});

it('reads narration one sentence per page before asking the server', () => {
  const actions = {
    advance: vi.fn(async () => beat(2, { text: '끝.' })),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      initialView={beat(1, { text: '19:20, 한강 트랙. 바람이 차다.' })}
      initialPlayerName="하준"
      actions={actions}
      onReturn={() => {}}
      animateText={false}
    />,
  );
  expect(screen.getByRole('region', { name: '대화창' }).textContent).toContain('19:20, 한강 트랙.');
  fireEvent.keyDown(document.body, { key: ' ' });
  expect(screen.getByRole('region', { name: '대화창' }).textContent).toContain('바람이 차다.');
  expect(actions.advance).not.toHaveBeenCalled();
});

it('keeps the outfit the server sends, even for an expression that outfit lacks', () => {
  expect(portraitPath('heroine_a', 'smile', 'date')).toBe('characters/heroine_a/date/smile.png');
  expect(portraitPath('prince', 'sad', 'sportswear')).toMatch(/^characters\/prince\/sportswear\//);
});

it('asks the player to name the app and fills the name in later lines', async () => {
  const actions = {
    advance: vi.fn(async () =>
      beat(
        2,
        { text: '노트 여백의 네모 칸에 이름을 적었다. ‘{앱이름}’.' },
        { title: '앱 이름 짓기' },
      ),
    ),
    choose: vi.fn(),
    saveName: vi.fn(),
    saveGivenName: vi.fn(async (key: 'app_name', name: string) => ({ [key]: name })),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(1, { text: '앱 이름을 입력하세요.', input: 'app_name' })}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  expect(screen.getByRole('button', { name: '다음 대사' })).toHaveProperty('disabled', true);
  expect(
    screen.getByText(/2인 프로젝트 과제는 종이 명단을 대신할 러닝 모임 신청 앱이에요/, {
      selector: '.name-input__prompt',
    }),
  ).toBeTruthy();
  const input = screen.getByLabelText('러닝 모임 신청 앱 이름');
  fireEvent.change(input, { target: { value: '모여라' } });
  fireEvent.submit(input);
  await waitFor(() => expect(actions.saveGivenName).toHaveBeenCalledWith('app_name', '모여라'));
  expect(actions.saveName).not.toHaveBeenCalled();
  expect(await screen.findByText(/‘모여라’/)).toBeTruthy();
});

it('shows the choice question without repeating the preceding spoken line', async () => {
  const actions = {
    advance: vi.fn(async () =>
      beat(
        2,
        { text: '달리가 페이스를 지적한다. 어떻게 받아칠까?' },
        { choices: [{ id: 'a', label: '내기를 건다.', line: '그럼 내기할래요?' }] },
        'awaiting_choice',
      ),
    ),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(1, {
        text: '오래 못 간다니, 제 페이스가 그렇게 티 나나요? 그래도 조금 더 달려볼게요.',
        speaker_id: 'player',
      })}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  await screen.findByRole('button', { name: '내기를 건다.' });
  const box = screen.getAllByRole('status')[0];
  expect(box.textContent).toContain('달리가 페이스를 지적한다. 어떻게 받아칠까?');
  expect(box.textContent).not.toContain('오래 못 간다니');
});

it('replaces the preceding narration with the choice question', async () => {
  const actions = {
    advance: vi.fn(async () =>
      beat(
        2,
        { text: '누구와 시간을 보낼까?' },
        { choices: [{ id: 'a', label: '서윤과 보낸다.' }] },
        'awaiting_choice',
      ),
    ),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(1, { text: '12월 5일 토요일 저녁. 오늘 저녁은 한 사람과 보낼 수 있다.' })}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  const next = () => fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  expect(screen.getAllByRole('status')[0].textContent).toBe('12월 5일 토요일 저녁.');
  next();
  expect(screen.getAllByRole('status')[0].textContent).toBe('오늘 저녁은 한 사람과 보낼 수 있다.');
  next();
  await screen.findByRole('button', { name: '서윤과 보낸다.' });
  expect(screen.getAllByRole('status')[0].textContent).toBe('누구와 시간을 보낼까?');
});

it('shows a short date card only when the day changes, and Space skips it', async () => {
  const actions = {
    advance: vi
      .fn()
      .mockResolvedValueOnce(beat(2, { text: '같은 날 다른 장면.' }, { id: 'later_today' }))
      .mockResolvedValueOnce(beat(3, { text: '다음 날 아침.' }, { date: '12-05' })),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(1, { text: '첫 장면.' })}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  const next = () => fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  next();
  await screen.findByText('같은 날 다른 장면.', { selector: '[role="status"]' });
  expect(screen.queryByText('12월 1일 (화)')).toBeNull();
  next();
  expect(await screen.findByText('12월 5일 (토)')).toBeTruthy();
  fireEvent.keyDown(window, { key: ' ' });
  await waitFor(() => expect(screen.queryByText('12월 5일 (토)')).toBeNull());
  expect(actions.advance).toHaveBeenCalledTimes(2);
});

it('shows the waiting notice only when the server is slow', async () => {
  let answer: (view: SessionView) => void = () => {};
  const actions = {
    advance: vi
      .fn()
      .mockResolvedValueOnce(beat(2, { text: '바로 온 대사.' }))
      .mockImplementationOnce(
        () =>
          new Promise<SessionView>((resolve) => {
            answer = resolve;
          }),
      ),
    choose: vi.fn(),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(1, { text: '첫 장면.' })}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  const next = () => fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  next();
  await screen.findByText('바로 온 대사.', { selector: '[role="status"]' });
  expect(screen.queryByText('장면을 준비하고 있어요…')).toBeNull();
  next();
  expect(screen.queryByText('장면을 준비하고 있어요…')).toBeNull();
  expect(await screen.findByText('장면을 준비하고 있어요…', {}, { timeout: 2000 })).toBeTruthy();
  answer(beat(3, { text: '늦게 온 대사.' }));
  await waitFor(() => expect(screen.queryByText('장면을 준비하고 있어요…')).toBeNull());
});

it('does not show the chosen line twice when the next turn comes without a reply', async () => {
  const line = '느린 게 아니라 벌써 네 바퀴째예요. 내기라도 걸어보실래요?';
  const actions = {
    advance: vi.fn(),
    choose: vi.fn(async () =>
      beat(
        3,
        { text: '무엇을 걸까?' },
        { choices: [{ id: 'b', label: '저녁을 건다.', line: '진 사람이 저녁 사요.' }] },
        'awaiting_choice',
      ),
    ),
    saveName: vi.fn(),
    save: vi.fn(),
    chat: vi.fn(),
  };
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={beat(
        2,
        { text: '어떻게 받아칠까?' },
        { choices: [{ id: 'a', label: '내기를 건다.', line }] },
        'awaiting_choice',
      )}
      actions={actions}
      onReturn={() => {}}
    />,
  );
  fireEvent.click(screen.getByRole('button', { name: '내기를 건다.' }));
  // The next options come straight under the line, without another press or a second typing.
  expect(await screen.findByRole('button', { name: '저녁을 건다.' })).toBeTruthy();
  expect(screen.getAllByText(line).length).toBeGreaterThan(0);
  expect(actions.advance).not.toHaveBeenCalled();
});

it('ends on the last line without a separate result card', () => {
  const view = {
    ...beat(9, { text: '달리는 고개를 저었다.' }, {}, 'ended'),
    ending: { outcome: 'rejected', target_id: 'heroine_c' },
  } as SessionView;
  render(
    <GameScreen
      animateText={false}
      initialPlayerName="하준"
      initialView={view}
      actions={{
        advance: vi.fn(),
        choose: vi.fn(),
        saveName: vi.fn(),
        save: vi.fn(),
        chat: vi.fn(),
      }}
      onReturn={() => {}}
    />,
  );
  expect(screen.queryByText(/고백 실패/)).toBeNull();
});
