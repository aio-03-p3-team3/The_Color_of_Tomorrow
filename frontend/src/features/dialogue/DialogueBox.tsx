import { ChevronDown, CornerUpLeft } from 'lucide-react';
import type { ReactNode } from 'react';
import './DialogueBox.css';

interface DialogueBoxProps {
  speaker?: string;
  text: string;
  visibleText: string;
  page: number;
  pageCount: number;
  action: 'reveal' | 'next' | 'return';
  onAdvance: () => void;
  advanceDisabled?: boolean;
  children?: ReactNode;
  /** Replaces the line text, e.g. the free chat input written directly in the box. */
  editor?: ReactNode;
}

const actionLabels = {
  reveal: '대사 전체 보기',
  next: '다음 대사',
  return: '타이틀로 돌아가기',
};

export function DialogueBox({
  speaker,
  text,
  visibleText,
  page,
  pageCount,
  action,
  onAdvance,
  advanceDisabled = false,
  children,
  editor,
}: DialogueBoxProps) {
  const ActionIcon = action === 'return' ? CornerUpLeft : ChevronDown;

  return (
    <section className="dialogue-box" aria-label="대화창">
      <div className="dialogue-box__frame" aria-hidden="true">
        <span className="dialogue-box__corner" />
        <span className="dialogue-box__corner" />
        <span className="dialogue-box__corner" />
        <span className="dialogue-box__corner" />
      </div>
      <div className="dialogue-box__watermark" aria-hidden="true" />
      {speaker && (
        <span className="dialogue-box__name" aria-hidden="true">
          {speaker}
        </span>
      )}
      {editor ?? (
        <div className="dialogue-box__text" aria-hidden="true">
          <span className="dialogue-box__measure">{text}</span>
          <p>{visibleText}</p>
        </div>
      )}
      <p className="sr-only" role="status">
        {speaker ? `${speaker}, ` : ''}
        {text}
      </p>
      <footer className="dialogue-box__footer">
        <span className="dialogue-box__page">
          <span aria-hidden="true">
            {page} / {pageCount}
          </span>
          <span className="sr-only">
            전체 {pageCount}개 대사 중 {page}번째
          </span>
        </span>
        <button
          className="dialogue-box__advance"
          type="button"
          disabled={advanceDisabled}
          onClick={onAdvance}
        >
          {actionLabels[action]}
          <ActionIcon size={20} strokeWidth={1.8} aria-hidden="true" />
        </button>
      </footer>
      {children}
    </section>
  );
}
