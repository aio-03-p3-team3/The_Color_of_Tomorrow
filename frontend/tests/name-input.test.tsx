import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { DialogueScreen } from '../src/features/dialogue/DialogueScreen';
import { prologueLines } from '../src/features/dialogue/prologue';

afterEach(cleanup);

const nameLine = prologueLines.findIndex((line) => line.input === 'name');
const aliasLine = prologueLines.findIndex((line) => line.text.includes('{가명}'));

it('waits for a name, refuses the real name, and saves the chosen one', async () => {
  const onNameSubmit = vi.fn((name: string) => name);
  render(
    <DialogueScreen
      initialLine={nameLine}
      animateText={false}
      onReturn={() => {}}
      onNameSubmit={onNameSubmit}
    />,
  );
  expect(screen.getByRole('button', { name: '다음 대사' })).toHaveProperty('disabled', true);

  const input = screen.getByLabelText('궁 밖에서 쓸 이름');
  fireEvent.change(input, { target: { value: '이율' } });
  fireEvent.submit(screen.getByLabelText('궁 밖에서 쓸 이름'));
  expect(screen.getByRole('alert').textContent).toContain('본명');
  expect(onNameSubmit).not.toHaveBeenCalled();

  fireEvent.change(input, { target: { value: ' 하준 ' } });
  fireEvent.submit(screen.getByLabelText('궁 밖에서 쓸 이름'));
  await waitFor(() => expect(onNameSubmit).toHaveBeenCalledWith('하준'));
  await waitFor(() =>
    expect(screen.getByRole('status').textContent).toContain(prologueLines[nameLine + 1].text),
  );
});

it('uses 강이준 for a blank name and fills it into later lines', async () => {
  const onNameSubmit = vi.fn((name: string) => name);
  render(
    <DialogueScreen
      initialLine={nameLine}
      animateText={false}
      onReturn={() => {}}
      onNameSubmit={onNameSubmit}
    />,
  );
  fireEvent.submit(screen.getByLabelText('궁 밖에서 쓸 이름'));
  await waitFor(() => expect(onNameSubmit).toHaveBeenCalledWith('강이준'));
  cleanup();

  render(
    <DialogueScreen
      initialLine={aliasLine}
      animateText={false}
      onReturn={() => {}}
      playerName="하준"
    />,
  );
  expect(screen.getByRole('status').textContent).toContain('하준 님');
});

it('keeps the name prompt inside the dialogue box', () => {
  render(<DialogueScreen initialLine={nameLine} animateText={false} onReturn={() => {}} />);
  const box = screen.getByRole('region', { name: '대화창' });
  expect(box.textContent).toContain('이름을 입력하세요');
});

it('reads narration one sentence per page', () => {
  const place = prologueLines.findIndex((line) => line.text.startsWith('09:58'));
  expect(prologueLines[place].text).toBe('09:58, SK엔코아 신대방 교육관 402호.');
  expect(prologueLines[place + 1].text).toBe('첫 수업 전, 실습 명단에 이름을 올리는 시간이다.');
});
