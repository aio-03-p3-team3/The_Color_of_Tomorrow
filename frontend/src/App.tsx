import { useMemo, useState } from 'react';
import {
  advanceGame,
  chatGame,
  chooseGame,
  connectGame,
  GameApiError,
  type GameConnection,
  listSaves,
  loadSave,
  type ResumedGame,
  resumeLatest,
  type SaveSlot,
  type SessionView,
  saveGame,
  savePlayerName,
} from './api/client';
import { type GameActions, GameScreen } from './features/game/GameScreen';
import { SaveList } from './features/game/SaveList';
import { StartScreen } from './features/start-screen/StartScreen';

type Mode =
  | { kind: 'title'; saves?: SaveSlot[] }
  | { kind: 'server'; game: GameConnection; view: SessionView; playerName?: string };

const OFFLINE_MESSAGE =
  '게임 서버(api)에 닿지 못했습니다. 저장소 루트에서 make dev-up으로 실행해 주세요. docker compose up만 하면 api 포트(8000)가 열리지 않습니다.';

/** Explain why the server game could not start instead of silently playing offline. */
function serverProblem(error: unknown) {
  if (!(error instanceof GameApiError) || !error.code) return OFFLINE_MESSAGE;
  if (error.code === 'AUTH_NOT_CONFIGURED')
    return '.env에 JWT_SECRET_KEY(32바이트 이상)가 없어 게임 계정을 만들 수 없습니다. 설정한 뒤 docker compose up --build로 다시 실행해 주세요.';
  return `게임을 시작하지 못했습니다: ${error.message} (${error.code})`;
}

function bind(game: GameConnection): GameActions {
  return {
    advance: (revision) => advanceGame(game, revision),
    choose: (revision, choiceId) => chooseGame(game, revision, choiceId),
    saveName: (name) => savePlayerName(game, name),
    save: (revision) => saveGame(game, revision),
    chat: (revision, text) => chatGame(game, revision, text),
  };
}

export function App() {
  const [mode, setMode] = useState<Mode>({ kind: 'title' });
  const actions = useMemo(() => (mode.kind === 'server' ? bind(mode.game) : null), [mode]);
  const toTitle = () => setMode({ kind: 'title' });
  const play = ({ game, view, playerName }: ResumedGame) =>
    setMode({ kind: 'server', game, view, playerName: playerName ?? undefined });

  async function start() {
    try {
      const { game, view } = await connectGame();
      setMode({ kind: 'server', game, view });
    } catch (error) {
      // Do not fall back to the built-in 16-line prologue: it ends at the title and hides the cause.
      console.warn(error);
      return serverProblem(error);
    }
  }

  async function resume() {
    try {
      const latest = await resumeLatest();
      if (!latest) return '이어할 기록이 없습니다.';
      play(latest);
    } catch (error) {
      console.warn(error);
      return serverProblem(error);
    }
  }

  async function openSaves() {
    try {
      const saves = await listSaves();
      if (saves.length === 0) return '불러올 저장 기록이 없습니다.';
      setMode({ kind: 'title', saves });
    } catch (error) {
      console.warn(error);
      return serverProblem(error);
    }
  }

  async function load(save: SaveSlot) {
    try {
      play(await loadSave(save.id));
    } catch (error) {
      console.warn(error);
      toTitle();
    }
  }

  if (mode.kind === 'server' && actions)
    return (
      <GameScreen
        key={mode.game.sessionId}
        focusOnMount
        initialView={mode.view}
        initialPlayerName={mode.playerName}
        actions={actions}
        onReturn={toTitle}
      />
    );
  return (
    <>
      <StartScreen onStart={start} onResume={resume} onLoad={openSaves} />
      {mode.kind === 'title' && mode.saves && (
        <SaveList saves={mode.saves} onPick={load} onClose={toTitle} />
      )}
    </>
  );
}
