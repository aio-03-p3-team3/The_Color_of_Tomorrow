import { BookOpen, House, Play, Save, X } from 'lucide-react';
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { GivenNameKey, GivenNames, SessionView } from '../../api/client';
import { resolveBackground } from '../dialogue/backgrounds';
import { DialogueBox } from '../dialogue/DialogueBox';
import { fitPages } from '../dialogue/fitText';
import { NameInput } from '../dialogue/NameInput';
import { narrationPages } from '../dialogue/pages';
import {
  checkGivenName,
  DEFAULT_PLAYER_NAME,
  GIVEN_NAMES,
  withNames,
} from '../dialogue/playerName';
import { assetUrl } from '../dialogue/prologue';
import { useAdvanceKeys } from '../dialogue/useAdvanceKeys';
import { ChatLine } from './ChatLine';
import { displaySecretaryName, portraitPath, princePortrait, speakerName } from './cast';
import { DateCard } from './DateCard';
import '../dialogue/DialogueScreen.css';
import './GameScreen.css';

/** Server calls the screen needs; App binds them to the current session. */
export interface GameActions {
  advance: (revision: number) => Promise<SessionView>;
  choose: (revision: number, choiceId: string) => Promise<SessionView>;
  saveName: (name: string) => Promise<string>;
  saveGivenName?: (key: GivenNameKey, name: string) => Promise<GivenNames>;
  save: (revision: number) => Promise<unknown>;
  chat: (revision: number, text: string) => Promise<SessionView>;
}

interface GameScreenProps {
  initialView: SessionView;
  actions: GameActions;
  onReturn: () => void;
  animateText?: boolean;
  focusOnMount?: boolean;
  /** The alias saved earlier, when continuing or loading a game. */
  initialPlayerName?: string;
  /** Names the player already gave things (the app, ...). */
  initialGivenNames?: GivenNames;
}

interface HistoryLine {
  key: string;
  speakerId?: string;
  speaker?: string;
  text: string;
  /** Whether 율 went by the alias when this line was read (kept for the history). */
  alias: boolean;
}

const HEROINES = new Set(['heroine_a', 'heroine_b', 'heroine_c']);
const DATE_CARD_MS = 1200;
const ENDING_LABELS = { couple: '커플 엔딩', rejected: '고백 실패', single: '싱글 엔딩' };

function formatDate(date: string) {
  const [month, day] = date.split('-').map(Number);
  return month && day ? `${month}월 ${day}일` : date;
}

// Scenes where 율's real name is known: the palace (진영), and from the 12/23 reveal on.
const REAL_NAME_SCENES = /^(palace_|reveal_|repair_|christmas_|confession_|ending_)/;

function realNameKnown(view: SessionView) {
  return (
    REAL_NAME_SCENES.test(view.scene.id) ||
    (view.scene.cast ?? []).includes('minjae') ||
    (view.scene.background_id ?? '').startsWith('palace_office')
  );
}

function lineOf(
  view: SessionView,
  fill: (text: string) => string,
  who: (id: string | null | undefined) => string | undefined,
) {
  const source = view.scene.lines.at(-1);
  return {
    speakerId: source?.speaker_id ?? undefined,
    speaker: who(source?.speaker_id),
    text: fill(source?.text ?? ''),
    input: source?.input ?? undefined,
  };
}

export function GameScreen({
  initialView,
  actions,
  onReturn,
  animateText = true,
  focusOnMount = false,
  initialPlayerName,
  initialGivenNames,
}: GameScreenProps) {
  const [view, setView] = useState(initialView);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [playerName, setPlayerName] = useState(initialPlayerName);
  const [givenNames, setGivenNames] = useState<GivenNames>(initialGivenNames ?? {});
  const [notice, setNotice] = useState('');
  const [visibleLength, setVisibleLength] = useState(0);
  const [auto, setAuto] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<HistoryLine[]>([]);
  const [heroine, setHeroine] = useState<string>();
  const [part, setPart] = useState(0);
  // The chosen option, shown once more as 율's line before the reply to it.
  const [echo, setEcho] = useState<string>();
  // Re-measure pages when the window (and so the dialogue box) changes size.
  const [boxSize, setBoxSize] = useState(0);
  // The text area exists only after the beat renders without an editor; measure again then.
  const [measuredFor, setMeasuredFor] = useState('');
  // A short card when the story reaches a new day (not for scene changes within a day).
  const [dateCard, setDateCard] = useState<string>();
  const shownDate = useRef(initialView.scene.date);
  const dialog = useRef<HTMLDialogElement>(null);
  const historyTitle = useId();
  const stage = useRef<HTMLElement>(null);

  const name = playerName ?? DEFAULT_PLAYER_NAME;
  const alias = !realNameKnown(view);
  const fillAs = (text: string, asAlias: boolean) =>
    withNames(displaySecretaryName(text), name, givenNames, asAlias);
  const fill = (text: string) => fillAs(text, alias);
  // 율's name tag shows the alias to everyone who only knows him by it.
  const who = (id: string | null | undefined) =>
    id === 'player' && alias ? name : speakerName(id);
  // At a choice or chat turn the server line is only the Director's question ("어떻게 할까?").
  // It is not a line anyone says: keep the last spoken line in the box and show the question
  // as a caption over the choices (or as the chat placeholder).
  const asking = !echo && view.status === 'awaiting_choice';
  const said = history.at(-1);
  const served = lineOf(view, fill, who);
  const beat = echo
    ? { speakerId: 'player', speaker: who('player'), text: echo, input: undefined }
    : asking && said
      ? {
          speakerId: said.speakerId,
          speaker: said.speaker,
          text: fillAs(said.text, said.alias),
          input: served.input,
        }
      : served;
  const keepsLastLine = !echo && asking && Boolean(said);
  const question = asking ? served.text : '';
  const choices = !echo && view.status === 'awaiting_choice' ? view.scene.choices : [];
  // Narration reads one sentence per page, and any text longer than the fixed box is split
  // into pages that fit; the server is asked for the next beat after the last page.
  const whole = Boolean(beat.input) || choices.length > 0;
  const pages = useMemo(() => {
    if (whole && !keepsLastLine) return [beat.text];
    const area =
      boxSize > 0 && measuredFor === beat.text
        ? stage.current?.querySelector<HTMLElement>('.dialogue-box__text')
        : null;
    const sentences = beat.speaker ? [beat.text] : narrationPages(beat.text);
    const all = sentences.flatMap((sentence) => fitPages(sentence, area));
    // At a choice turn the box keeps the line already read: show only where it ended,
    // instead of paging through it a second time.
    return keepsLastLine ? all.slice(-1) : all;
  }, [beat.text, beat.speaker, whole, boxSize, measuredFor, keepsLastLine]);
  const lastPage = part >= pages.length - 1;
  const line = { ...beat, text: pages[Math.min(part, pages.length - 1)] };
  const ended = !echo && view.status === 'ended';
  // The thing being named on this line, when it is a naming line (the app, ...).
  const naming = line.input === 'app_name' ? line.input : undefined;
  const waitingForName =
    (line.input === 'name' && playerName === undefined) ||
    (naming !== undefined && givenNames[naming] === undefined);
  const waitingForChat = line.input === 'chat' && !ended;
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  const revealing =
    animateText && !reducedMotion && !waitingForChat && visibleLength < line.text.length;
  const action = revealing ? 'reveal' : ended && lastPage ? 'return' : 'next';

  // The right-hand portrait follows the speaker, or another character on stage.
  const cast = view.scene.cast ?? Object.keys(view.scene.character_expressions);
  const onStage =
    (line.speakerId && (HEROINES.has(line.speakerId) || line.speakerId === 'minjae')
      ? line.speakerId
      : undefined) ??
    (heroine && cast.includes(heroine) ? heroine : undefined) ??
    cast.find((id) => HEROINES.has(id)) ??
    (cast.includes('minjae') ? 'minjae' : undefined);
  // 진영 keeps the pose the scenario set (reporting until it says otherwise), not one per line.
  const supportingExpression =
    onStage === 'minjae'
      ? (view.scene.character_expressions.minjae ?? 'reporting')
      : onStage
        ? view.scene.character_expressions[onStage]
        : undefined;
  const supportingPortrait = onStage
    ? portraitPath(onStage, supportingExpression, view.scene.character_outfits?.[onStage])
    : undefined;
  const portraits = [
    {
      id: 'player',
      path: princePortrait(
        view.scene.character_expressions.player,
        view.scene.character_outfits?.player,
      ),
    },
    ...(onStage && supportingPortrait ? [{ id: onStage, path: supportingPortrait }] : []),
  ];
  const background = resolveBackground(view.scene.background_id ?? undefined);

  useEffect(() => {
    const date = view.scene.date;
    if (date && date !== shownDate.current) setDateCard(date);
    shownDate.current = date;
  }, [view.scene.date]);

  useEffect(() => {
    if (!dateCard) return;
    const timer = window.setTimeout(() => setDateCard(undefined), DATE_CARD_MS);
    return () => window.clearTimeout(timer);
  }, [dateCard]);

  // Record each new beat once, so the history dialog shows what the player actually read.
  useEffect(() => {
    const current = view.scene.lines.at(-1);
    if (!current || view.status === 'awaiting_choice') return;
    setHistory((lines) => {
      const key = `${view.revision}:${view.scene.id}`;
      if (lines.at(-1)?.key === key) return lines;
      return [
        ...lines,
        {
          key,
          speakerId: current.speaker_id ?? undefined,
          speaker:
            current.speaker_id === 'player' && !realNameKnown(view)
              ? name
              : speakerName(current.speaker_id),
          text: current.text,
          alias: !realNameKnown(view),
        },
      ];
    });
    if (current.speaker_id && HEROINES.has(current.speaker_id)) setHeroine(current.speaker_id);
  }, [view, name]);

  useEffect(() => {
    if (focusOnMount) stage.current?.focus({ preventScroll: true });
  }, [focusOnMount]);

  useLayoutEffect(() => {
    const measure = () => setBoxSize(window.innerWidth * 10_000 + window.innerHeight);
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
  }, []);

  useLayoutEffect(() => setMeasuredFor(beat.text), [beat.text]);

  useEffect(() => {
    if (!revealing || historyOpen) return;
    const timer = window.setTimeout(() => setVisibleLength(visibleLength + 1), 35);
    return () => window.clearTimeout(timer);
  }, [revealing, historyOpen, visibleLength]);

  const run = useCallback(async (next: () => Promise<SessionView>, keepLine = false) => {
    setBusy(true);
    setError('');
    try {
      setView(await next());
      setPart(0);
      // Keep the echoed choice on screen as it is; the reply starts on the next press.
      if (!keepLine) setVisibleLength(0);
    } catch (failure) {
      setEcho(undefined);
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }, []);

  const advance = useCallback(() => {
    if (dateCard) {
      setDateCard(undefined);
      return;
    }
    if (dialog.current?.open || busy) return;
    if (revealing) {
      setVisibleLength(line.text.length);
      return;
    }
    if (waitingForName || waitingForChat || choices.length > 0) return;
    if (echo) {
      setEcho(undefined);
      setPart(0);
      setVisibleLength(0);
      return;
    }
    if (!lastPage) {
      setPart(part + 1);
      setVisibleLength(0);
      return;
    }
    if (ended) {
      onReturn();
      return;
    }
    void run(() => actions.advance(view.revision));
  }, [
    actions,
    busy,
    choices.length,
    dateCard,
    echo,
    ended,
    lastPage,
    line.text.length,
    onReturn,
    part,
    revealing,
    run,
    view.revision,
    waitingForName,
    waitingForChat,
  ]);

  function choose(choiceId: string, line: string | undefined) {
    // Show 율's spoken line for the option (not the button's action text), when there is one.
    if (!line) {
      void run(() => actions.choose(view.revision, choiceId));
      return;
    }
    setEcho(line);
    setVisibleLength(0);
    setHistory((lines) => [
      ...lines,
      { key: `choice:${view.revision}`, speaker: who('player'), text: line, alias },
    ]);
    void run(() => actions.choose(view.revision, choiceId), true);
  }

  function sendChat(text: string) {
    setEcho(text);
    setVisibleLength(0);
    setHistory((lines) => [
      ...lines,
      { key: `chat:${view.revision}`, speaker: who('player'), text, alias },
    ]);
    void run(() => actions.chat(view.revision, text), true);
  }

  async function submitName(chosen: string) {
    if (naming) {
      const key = naming;
      const saved = await (actions.saveGivenName?.(key, chosen) ?? Promise.reject()).catch(() => ({
        ...givenNames,
        [key]: chosen,
      }));
      setGivenNames(saved);
    } else {
      const saved = await actions.saveName(chosen).catch(() => chosen);
      setPlayerName(saved);
    }
    await run(() => actions.advance(view.revision));
  }

  useEffect(() => {
    if (
      !auto ||
      busy ||
      revealing ||
      historyOpen ||
      waitingForName ||
      waitingForChat ||
      choices.length ||
      ended
    )
      return;
    const timer = window.setTimeout(advance, 2200);
    return () => window.clearTimeout(timer);
  }, [
    advance,
    auto,
    busy,
    choices.length,
    ended,
    historyOpen,
    revealing,
    waitingForChat,
    waitingForName,
  ]);

  useAdvanceKeys(advance, () => Boolean(dialog.current?.open));

  async function save() {
    setError('');
    try {
      await actions.save(view.revision);
      setNotice('저장했어요. 시작 화면의 불러오기에서 이어서 할 수 있어요.');
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }

  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(''), 2500);
    return () => window.clearTimeout(timer);
  }, [notice]);

  function openHistory() {
    dialog.current?.showModal();
    setHistoryOpen(true);
  }

  const settled = !revealing;
  let overlay = null;
  if (settled && error) {
    overlay = (
      <div className="game-notice" data-kind="error" role="alert">
        <span>{error}</span>
        <button type="button" onClick={() => setError('')}>
          닫기
        </button>
      </div>
    );
  } else if (settled && notice && !waitingForName && choices.length === 0) {
    overlay = (
      <div className="game-notice" role="status">
        {notice}
      </div>
    );
  } else if (settled && busy) {
    overlay = (
      <div className="game-notice" role="status">
        장면을 준비하고 있어요…
      </div>
    );
  } else if (settled && choices.length > 0) {
    overlay = (
      <div className="game-choices" data-keep-keys>
        {question && <p className="game-choices__question">{question}</p>}
        <ul aria-label={question || '선택지'}>
          {choices.map((choice) => (
            <li key={choice.id}>
              <button
                type="button"
                disabled={busy}
                onClick={() => choose(choice.id, choice.line ? fill(choice.line) : undefined)}
              >
                {fill(choice.label)}
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  } else if (settled && ended && view.ending) {
    overlay = (
      <div className="game-notice" role="status">
        {ENDING_LABELS[view.ending.outcome]}
        {view.ending.target_id ? ` · ${speakerName(view.ending.target_id)}` : ''}
      </div>
    );
  }

  return (
    <main
      className="dialogue-stage"
      aria-label="게임 대화 화면"
      aria-busy={busy}
      ref={stage}
      tabIndex={-1}
    >
      <div className="dialogue-stage__scene">
        <img
          className="dialogue-stage__background"
          key={background.path}
          src={assetUrl(background.path)}
          alt=""
          onError={(event) => {
            event.currentTarget.hidden = true;
          }}
          fetchPriority="high"
          width={1672}
          height={941}
        />
        <header className="dialogue-stage__header">
          <div className="dialogue-stage__chapter">
            <p>{formatDate(view.scene.date)}</p>
            <h1>{fill(view.scene.title)}</h1>
          </div>
          <nav className="dialogue-stage__tools" aria-label="대화 메뉴">
            <button type="button" disabled={busy} onClick={save}>
              <Save size={18} aria-hidden="true" /> 저장
            </button>
            <button type="button" onClick={openHistory}>
              <BookOpen size={18} aria-hidden="true" /> 기록
            </button>
            <button
              type="button"
              disabled={ended}
              aria-pressed={auto && !ended}
              onClick={() => setAuto(!auto)}
            >
              <Play size={18} aria-hidden="true" /> 자동
            </button>
            <button type="button" onClick={onReturn}>
              <House size={18} aria-hidden="true" /> 타이틀
            </button>
          </nav>
        </header>

        <div className="dialogue-stage__cast" aria-hidden="true" data-visible="true">
          {portraits.map(({ id, path }) => (
            <img
              className="dialogue-stage__portrait"
              data-speaking={line.speakerId === id || undefined}
              src={assetUrl(path)}
              width={1024}
              height={1536}
              alt=""
              decoding="async"
              key={id}
            />
          ))}
        </div>

        {dateCard && <DateCard date={dateCard} onDone={() => setDateCard(undefined)} />}

        <DialogueBox
          speaker={line.speaker}
          text={line.text}
          visibleText={revealing ? line.text.slice(0, visibleLength) : line.text}
          page={history.length}
          pageCount={history.length}
          action={action}
          onAdvance={advance}
          advanceDisabled={
            busy || waitingForChat || (settled && (waitingForName || choices.length > 0))
          }
          editor={
            waitingForChat && !busy ? (
              <ChatLine prompt={question || line.text} disabled={busy} onSend={sendChat} />
            ) : settled && waitingForName && !busy ? (
              naming ? (
                <NameInput
                  key={naming}
                  prompt={line.text}
                  label={GIVEN_NAMES[naming].label}
                  fallback={GIVEN_NAMES[naming].fallback}
                  check={(value) => checkGivenName(value, GIVEN_NAMES[naming].fallback)}
                  onSubmit={submitName}
                />
              ) : (
                <NameInput prompt={line.text} onSubmit={submitName} />
              )
            ) : undefined
          }
        >
          {overlay}
        </DialogueBox>
      </div>

      <dialog
        ref={dialog}
        className="dialogue-history"
        aria-labelledby={historyTitle}
        onClose={() => setHistoryOpen(false)}
      >
        <header>
          <h2 id={historyTitle}>대화 기록</h2>
          <button type="button" aria-label="대화 기록 닫기" onClick={() => dialog.current?.close()}>
            <X size={20} aria-hidden="true" />
          </button>
        </header>
        <ol>
          {history.map((line) => (
            <li key={line.key}>
              <strong>{line.speaker ?? '내레이션'}</strong>
              <p>{fillAs(line.text, line.alias)}</p>
            </li>
          ))}
        </ol>
      </dialog>
    </main>
  );
}
