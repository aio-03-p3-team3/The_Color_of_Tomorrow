import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SaveList } from '../src/features/game/SaveList';

const save = {
  id: 's1',
  saved_at: '2026-12-16T01:00:00Z',
  game_date: '2026-12-03',
  scene_title: '진동벨',
};

describe('SaveList', () => {
  it('deletes a save only after confirming once', async () => {
    const onDelete = vi.fn().mockResolvedValue(undefined);
    render(<SaveList saves={[save]} onPick={vi.fn()} onDelete={onDelete} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /저장 삭제/, hidden: true }));
    expect(onDelete).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '취소', hidden: true }));
    expect(screen.queryByText('삭제할까요?')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /저장 삭제/, hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: '삭제', hidden: true }));
    await waitFor(() => expect(onDelete).toHaveBeenCalledWith(save));
  });
});
