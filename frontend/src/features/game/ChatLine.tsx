import { type FormEvent, type KeyboardEvent, useState } from 'react';
import './ChatLine.css';

export const CHAT_MAX_LENGTH = 120;

interface ChatLineProps {
  /** What the Director asks 율 to say; shown as the placeholder. */
  prompt: string;
  disabled?: boolean;
  onSend: (text: string) => void;
}

/** Free chat typed straight into the dialogue box, where the line would appear. */
export function ChatLine({ prompt, disabled = false, onSend }: ChatLineProps) {
  const [text, setText] = useState('');

  function send(event?: FormEvent) {
    event?.preventDefault();
    const line = text.split(/\s+/).filter(Boolean).join(' ');
    if (!line || disabled) return;
    onSend(line);
    setText('');
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) send(event);
  }

  return (
    <form className="chat-line" onSubmit={send}>
      <textarea
        aria-label={`율의 대사 입력: ${prompt}`}
        value={text}
        placeholder={prompt}
        maxLength={CHAT_MAX_LENGTH}
        rows={2}
        disabled={disabled}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={onKeyDown}
        // biome-ignore lint/a11y/noAutofocus: the chat line is the only action on this beat.
        autoFocus
      />
      <span className="chat-line__count" aria-hidden="true">
        {text.length} / {CHAT_MAX_LENGTH} · Enter로 말하기
      </span>
    </form>
  );
}
