import { type FormEvent, useState } from 'react';
import { checkPlayerName, DEFAULT_PLAYER_NAME } from './playerName';
import './NameInput.css';

interface NameInputProps {
  /** The narration line asking for the name; stays visible above the input. */
  prompt: string;
  onSubmit: (name: string) => Promise<void> | void;
  /** Accessible label of the input; the player's alias by default. */
  label?: string;
  /** The name used when the input is left blank. */
  fallback?: string;
  check?: (value: string) => { name: string } | { error: string };
}

/** The alias typed straight into the dialogue box, like the free chat line. */
export function NameInput({
  prompt,
  onSubmit,
  label = '궁 밖에서 쓸 이름',
  fallback = DEFAULT_PLAYER_NAME,
  check = checkPlayerName,
}: NameInputProps) {
  const [value, setValue] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const result = check(value);
    if ('error' in result) {
      setError(result.error);
      return;
    }
    setSaving(true);
    try {
      await onSubmit(result.name);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="name-input" onSubmit={submit}>
      <p className="name-input__prompt">{prompt}</p>
      <input
        aria-label={label}
        value={value}
        maxLength={12}
        placeholder={fallback}
        autoComplete="off"
        disabled={saving}
        aria-invalid={error ? true : undefined}
        onChange={(event) => {
          setValue(event.target.value);
          setError('');
        }}
        // biome-ignore lint/a11y/noAutofocus: the name prompt is the only action on this line.
        autoFocus
      />
      {error ? (
        <span className="name-input__hint" role="alert">
          {error}
        </span>
      ) : (
        <span className="name-input__hint">
          {saving ? '저장 중…' : `Enter로 정하기 · 비우면 ${fallback}`}
        </span>
      )}
    </form>
  );
}
