import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../src/App.tsx';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('renders the start menu and updates the status for each selection', async () => {
  localStorage.clear();
  render(<App />);

  expect(
    screen.getByRole('img', { name: '황태자 전하의 고백공격은 자동 재시도 됩니다' }),
  ).toBeTruthy();

  const status = screen.getByRole('status');
  expect(status.textContent).toBe('');

  const menuFeedback = [
    ['이어하기', '이어할 기록이 없습니다.'],
    ['불러오기', '불러올 저장 기록이 없습니다.'],
    ['환경설정', '환경설정 화면은 다음 단계에서 연결됩니다.'],
    ['게임 종료', '게임을 종료하려면 이 창을 닫아 주세요.'],
  ];

  for (const [label, message] of menuFeedback) {
    fireEvent.click(screen.getByRole('button', { name: label }));
    await waitFor(() => expect(status.textContent).toBe(message));
  }
});

it('explains a missing game server instead of playing the offline prologue', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  render(<App />);

  fireEvent.click(screen.getByRole('button', { name: '처음부터' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('make dev-up'));
  expect(screen.getByRole('button', { name: '처음부터' })).toBeTruthy();
});

it('points to JWT_SECRET_KEY when the server cannot create accounts', async () => {
  localStorage.clear();
  const body = { code: 'AUTH_NOT_CONFIGURED', message: '인증 설정을 확인해 주세요.' };
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 503 })),
  );
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  render(<App />);

  fireEvent.click(screen.getByRole('button', { name: '처음부터' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toContain('JWT_SECRET_KEY'));
});
