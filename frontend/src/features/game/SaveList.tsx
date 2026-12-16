import { X } from 'lucide-react';
import { useEffect, useId, useRef } from 'react';
import type { SaveSlot } from '../../api/client';
import './SaveList.css';

interface SaveListProps {
  saves: readonly SaveSlot[];
  onPick: (save: SaveSlot) => void;
  onClose: () => void;
}

function savedAt(value: string) {
  return new Date(value).toLocaleString('ko-KR', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function gameDate(value: string) {
  const [, month, day] = value.split('-').map(Number);
  return month && day ? `${month}월 ${day}일` : value;
}

/** 불러오기: pick one of the account's manual saves. */
export function SaveList({ saves, onPick, onClose }: SaveListProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();

  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal?.();
  }, []);

  return (
    <dialog ref={dialog} className="save-list" aria-labelledby={title} onClose={onClose}>
      <header>
        <h2 id={title}>불러오기</h2>
        <button type="button" aria-label="불러오기 닫기" onClick={onClose}>
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <ol>
        {saves.map((save) => (
          <li key={save.id}>
            <button type="button" onClick={() => onPick(save)}>
              <strong>
                {gameDate(save.game_date)} · {save.scene_title}
              </strong>
              <span>{savedAt(save.saved_at)} 저장</span>
            </button>
          </li>
        ))}
      </ol>
    </dialog>
  );
}
