import { BookOpen, House, Play, X } from 'lucide-react';
import { type KeyboardEvent, useCallback, useEffect, useId, useRef, useState } from 'react';
import { DialogueBox } from './DialogueBox';
import { assetUrl, cafeArt, prologueLines } from './prologue';
import './DialogueScreen.css';

interface DialogueScreenProps {
  onReturn: () => void;
  initialLine?: number;
  animateText?: boolean;
  focusOnMount?: boolean;
}

export function DialogueScreen({
  onReturn,
  initialLine = 0,
  animateText = true,
  focusOnMount = false,
}: DialogueScreenProps) {
  const lastLine = prologueLines.length - 1;
  const [index, setIndex] = useState(Math.min(lastLine, Math.max(0, Math.trunc(initialLine) || 0)));
  const [visibleLength, setVisibleLength] = useState(0);
  const [auto, setAuto] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const history = useRef<HTMLDialogElement>(null);
  const historyTitle = useId();
  const stage = useRef<HTMLElement>(null);
  const line = prologueLines[index];
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const revealing = animateText && !reducedMotion && visibleLength < line.text.length;
  const action = revealing ? 'reveal' : index === lastLine ? 'return' : 'next';

  useEffect(() => {
    if (focusOnMount) stage.current?.focus({ preventScroll: true });
  }, [focusOnMount]);

  useEffect(() => {
    if (!revealing || historyOpen) return;
    const timer = window.setTimeout(() => setVisibleLength(visibleLength + 1), 35);
    return () => window.clearTimeout(timer);
  }, [revealing, historyOpen, visibleLength]);

  const advance = useCallback(() => {
    if (history.current?.open) return;
    if (revealing) {
      setVisibleLength(line.text.length);
      return;
    }
    if (index === lastLine) {
      onReturn();
      return;
    }
    setIndex(index + 1);
    setVisibleLength(0);
  }, [index, lastLine, line.text.length, onReturn, revealing]);

  useEffect(() => {
    if (!auto || revealing || historyOpen || index === lastLine) return;
    const timer = window.setTimeout(advance, 2200);
    return () => window.clearTimeout(timer);
  }, [advance, auto, historyOpen, index, lastLine, revealing]);

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    if (
      event.defaultPrevented ||
      event.repeat ||
      event.altKey ||
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey
    )
      return;
    if (history.current?.open) return;
    if (
      event.target instanceof HTMLElement &&
      event.target.closest('button, a, input, select, textarea, [contenteditable]')
    )
      return;
    event.preventDefault();
    advance();
  }

  function openHistory() {
    history.current?.showModal();
    setHistoryOpen(true);
  }

  return (
    <main
      className="dialogue-stage"
      aria-label="프롤로그 대화 화면"
      ref={stage}
      tabIndex={-1}
      onKeyDown={onKeyDown}
    >
      <div className="dialogue-stage__scene">
        <img
          className="dialogue-stage__background"
          src={assetUrl(cafeArt.background)}
          alt=""
          fetchPriority="high"
          width={1672}
          height={941}
        />
        <header className="dialogue-stage__header">
          <div className="dialogue-stage__chapter">
            <p>
              프롤로그 <span aria-hidden="true">·</span> 12월 10일
            </p>
            <h1>눈이 그치기 전에</h1>
          </div>
          <nav className="dialogue-stage__tools" aria-label="대화 메뉴">
            <button type="button" onClick={openHistory}>
              <BookOpen size={18} aria-hidden="true" /> 기록
            </button>
            <button
              type="button"
              disabled={index === lastLine}
              aria-pressed={auto && index < lastLine}
              onClick={() => setAuto(!auto)}
            >
              <Play size={18} aria-hidden="true" /> 자동
            </button>
            <button type="button" onClick={onReturn}>
              <House size={18} aria-hidden="true" /> 타이틀
            </button>
          </nav>
        </header>

        <div className="dialogue-stage__cast" aria-hidden="true" data-visible={index >= 3}>
          {cafeArt.portraits.map(({ speaker, path }) => (
            <img
              className="dialogue-stage__portrait"
              data-speaking={line.speaker === speaker || undefined}
              src={assetUrl(path)}
              width={1024}
              height={1536}
              alt=""
              decoding="async"
              fetchPriority="low"
              key={speaker}
            />
          ))}
        </div>

        <DialogueBox
          speaker={line.speaker}
          text={line.text}
          visibleText={revealing ? line.text.slice(0, visibleLength) : line.text}
          page={index + 1}
          pageCount={prologueLines.length}
          action={action}
          onAdvance={advance}
        />
      </div>

      <dialog
        ref={history}
        className="dialogue-history"
        aria-labelledby={historyTitle}
        onClose={() => setHistoryOpen(false)}
      >
        <header>
          <h2 id={historyTitle}>대화 기록</h2>
          <button
            type="button"
            aria-label="대화 기록 닫기"
            onClick={() => history.current?.close()}
          >
            <X size={20} aria-hidden="true" />
          </button>
        </header>
        <ol>
          {prologueLines.slice(0, index + (revealing ? 0 : 1)).map(({ speaker, text }) => (
            <li key={text}>
              <strong>{speaker ?? '내레이션'}</strong>
              <p>{text}</p>
            </li>
          ))}
        </ol>
        {index === 0 && revealing && <p>아직 읽은 대사가 없습니다.</p>}
      </dialog>
    </main>
  );
}
