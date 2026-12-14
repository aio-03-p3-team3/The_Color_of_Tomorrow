import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { App } from '../src/App.tsx';

afterEach(cleanup);

it('renders the start screen and validates the player name', () => {
  render(<App />);

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(
    '황태자 전하의 고백공격은자동 재시도 됩니다',
  );

  fireEvent.click(screen.getByRole('button', { name: '시작' }));
  expect(screen.getByText('이름을 입력해 주세요.')).toBeTruthy();
  expect(screen.getByRole('textbox', { name: '플레이어 이름' })).toBe(document.activeElement);

  fireEvent.change(screen.getByRole('textbox', { name: '플레이어 이름' }), {
    target: { value: '서연' },
  });
  fireEvent.click(screen.getByRole('button', { name: '시작' }));
  expect(screen.getByText('서연님, 시작할 준비가 되었습니다.')).toBeTruthy();
});
