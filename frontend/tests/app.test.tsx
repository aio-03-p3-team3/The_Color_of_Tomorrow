import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { App } from '../src/App.tsx';

afterEach(cleanup);

it('renders the start menu and updates the status for each selection', () => {
  render(<App />);

  expect(
    screen.getByRole('img', { name: '황태자 전하의 고백공격은 자동 재시도 됩니다' }),
  ).toBeTruthy();

  const status = screen.getByRole('status');
  expect(status.textContent).toBe('');

  const menuFeedback = [
    ['이어하기', '이어할 기록이 없습니다.'],
    ['설정', '설정 화면은 다음 단계에서 연결됩니다.'],
    ['나가기', '나가려면 이 창을 닫아 주세요.'],
  ];

  for (const [label, message] of menuFeedback) {
    fireEvent.click(screen.getByRole('button', { name: label }));
    expect(status.textContent).toBe(message);
  }
});

it('opens the prologue, reveals the current line, advances, and returns to the title', () => {
  render(<App />);

  fireEvent.click(screen.getByRole('button', { name: '시작하기' }));
  expect(screen.getByRole('heading', { name: '눈이 그치기 전에' })).toBeTruthy();
  const firstLine = screen.getByRole('status').textContent;
  fireEvent.click(screen.getByRole('button', { name: '대사 전체 보기' }));
  expect(screen.getByRole('status').textContent).toBe(firstLine);

  fireEvent.click(screen.getByRole('button', { name: '다음 대사' }));
  expect(screen.getByRole('status').textContent).toContain('카페의 문을 밀었다');

  fireEvent.click(screen.getByRole('button', { name: '타이틀' }));
  expect(screen.getByRole('button', { name: '시작하기' })).toBeTruthy();
});
