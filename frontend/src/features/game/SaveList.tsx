import { Trash2, X } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { SaveSlot } from '../../api/client';
import './SaveList.css';

interface SaveListProps {
  saves: readonly SaveSlot[];
  onPick: (save: SaveSlot) => void;
  onDelete?: (save: SaveSlot) => Promise<void>;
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
export function SaveList({ saves, onPick, onDelete, onClose }: SaveListProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function remove(save: SaveSlot) {
    if (!onDelete) return;
    setBusy(true);
    try {
      await onDelete(save);
      setConfirming(null);
    } finally {
      setBusy(false);
    }
  }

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
            <button type="button" className="save-list__pick" onClick={() => onPick(save)}>
              <strong>
                {gameDate(save.game_date)} · {save.scene_title}
              </strong>
              <span>{savedAt(save.saved_at)} 저장</span>
            </button>
            {onDelete &&
              (confirming === save.id ? (
                <fieldset className="save-list__confirm" aria-label="저장 삭제 확인">
                  <span>삭제할까요?</span>
                  <button type="button" disabled={busy} onClick={() => remove(save)}>
                    삭제
                  </button>
                  <button type="button" disabled={busy} onClick={() => setConfirming(null)}>
                    취소
                  </button>
                </fieldset>
              ) : (
                <button
                  type="button"
                  className="save-list__delete"
                  aria-label={`${gameDate(save.game_date)} ${save.scene_title} 저장 삭제`}
                  onClick={() => setConfirming(save.id)}
                >
                  <Trash2 size={18} aria-hidden="true" />
                </button>
              ))}
          </li>
        ))}
      </ol>
    </dialog>
  );
}
