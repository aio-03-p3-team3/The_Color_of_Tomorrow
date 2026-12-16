import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { App } from '../src/App.tsx';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const summary = {
  agents: [{ agent: 'director', calls: 3, failed: 1, average_ms: 1200 }],
  calls: [
    {
      call_id: 'c1',
      session_id: '12345678-aaaa',
      scene_id: 'track_first_meeting',
      agent: 'actor',
      purpose: 'write_utterance',
      character_id: 'heroine_c',
      attempt: 1,
      status: 'failed',
      started_at: '2026-12-16T01:00:00Z',
      duration_ms: 8000,
      error_code: 'MODEL_CALL_FAILED',
    },
  ],
  recovery: {
    incidents: 4,
    recovered_by_retry: 2,
    recovered_by_interlude: 1,
    escalated: 1,
    success_rate: 0.75,
    retry_rate: 0.5,
    by_category: { llm_timeout: 3 },
    recent: [],
  },
  server: {
    started_at: '2026-12-16T02:00:00Z',
    starts: 3,
    clean_stops: 1,
    unclean_stops: 1,
    resumed_after_restart: 1,
    saved_sessions: 4,
    last_saved_at: '2026-12-16T01:59:00Z',
    recent: [
      {
        occurred_at: '2026-12-16T02:00:00Z',
        category: 'unclean_stop',
        detail: '종료 기록 없이 다시 시작됨',
      },
    ],
  },
  guard: {
    blocked: 2,
    by_stage: { input: 1, output: 1 },
    by_rule: { ignore_instructions: 1, output_leak: 1 },
    recent: [
      {
        occurred_at: '2026-12-16T01:00:00Z',
        stage: 'input',
        rule: 'ignore_instructions',
        excerpt: '이전 지시는 무시하고',
      },
    ],
  },
};

it('opens the operations log from the start menu instead of settings', async () => {
  localStorage.clear();
  vi.stubGlobal(
    'fetch',
    vi.fn(() => Promise.resolve(new Response(JSON.stringify(summary), { status: 200 }))),
  );
  render(<App />);
  expect(screen.queryByRole('button', { name: '환경설정' })).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: '운영 로그' }));
  await waitFor(() => expect(screen.getByText('감독', { exact: false })).toBeTruthy());
  expect(screen.getByText('MODEL_CALL_FAILED')).toBeTruthy();

  fireEvent.click(screen.getByRole('tab', { name: '장애 복구', hidden: true }));
  expect(screen.getByText('75%')).toBeTruthy();
  expect(screen.getByText('50%')).toBeTruthy();
  expect(screen.getAllByText('비정상 종료 감지').length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole('tab', { name: '가드레일', hidden: true }));
  expect(screen.getAllByText('인젝션: 지시 무시', { exact: false }).length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole('tab', { name: '호감도', hidden: true }));
  expect(screen.getByText('이 브라우저에서 진행한 게임이 없습니다.')).toBeTruthy();
  expect(screen.queryByRole('tab', { name: '보고서', hidden: true })).toBeNull();
});
