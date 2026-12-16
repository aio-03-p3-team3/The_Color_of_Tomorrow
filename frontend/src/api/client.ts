// Minimal game API client. Requests go to /api, which Vite proxies to FastAPI.

export interface GameConnection {
  token: string;
  sessionId: string;
}

/** One visible beat of the server story (backend/app/story.py SessionView). */
export interface SessionView {
  id: string;
  revision: number;
  scenario_id: string | null;
  status: 'reading' | 'awaiting_choice' | 'ended';
  scene: {
    id: string;
    date: string;
    title: string;
    lines: {
      text: string;
      speaker_id: string | null;
      expression: string | null;
      input?: 'name' | 'app_name' | 'chat' | null;
    }[];
    /** `line` is what 율 says when the option is picked; shown after the choice. */
    choices: { id: string; label: string; line?: string | null }[];
    background_id: string | null;
    bgm_id: string | null;
    character_expressions: Record<string, string>;
    /** Outfit per character: fixed for the day, sportswear allowed. */
    character_outfits?: Record<string, string>;
    cast?: string[];
  };
  ending: { outcome: 'couple' | 'rejected' | 'single'; target_id: string | null } | null;
}

/** An error the screen can explain, e.g. GENERATED_DIALOGUE_UNAVAILABLE without an OpenAI key. */
export class GameApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init: RequestInit = {}, token?: string): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    // Game errors use {detail: {code, message}}; auth errors use {code, message}.
    const detail = body?.detail ?? body;
    throw new GameApiError(
      response.status,
      typeof detail === 'object' ? detail?.code : undefined,
      (typeof detail === 'object' ? detail?.message : detail) ??
        `${init.method ?? 'GET'} ${path} → ${response.status}`,
    );
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const GUEST_KEY = 'the-color-of-tomorrow.guest';

interface GuestCredentials {
  email: string;
  password: string;
}

function storedGuest(): GuestCredentials | null {
  try {
    const raw = localStorage.getItem(GUEST_KEY);
    return raw ? (JSON.parse(raw) as GuestCredentials) : null;
  } catch {
    return null;
  }
}

async function login(credentials: GuestCredentials): Promise<string> {
  const { access_token } = await request<{ access_token: string }>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify(credentials),
  });
  return access_token;
}

/**
 * Sign in with this browser's guest account, creating it on first play.
 * The account is kept in localStorage so 이어하기 and 불러오기 find earlier saves.
 */
export async function guestToken(): Promise<string> {
  const saved = storedGuest();
  if (saved) {
    try {
      return await login(saved);
    } catch (error) {
      if (!(error instanceof GameApiError)) throw error;
      // The server database was reset; start a fresh guest account below.
    }
  }
  const credentials = {
    email: `guest-${crypto.randomUUID()}@example.com`,
    password: crypto.randomUUID(),
  };
  await request('/api/auth/register', { method: 'POST', body: JSON.stringify(credentials) });
  localStorage.setItem(GUEST_KEY, JSON.stringify(credentials));
  return login(credentials);
}

/** Create a game session on the server and return its first beat. */
export async function connectGame(): Promise<{ game: GameConnection; view: SessionView }> {
  const token = await guestToken();
  const view = await request<SessionView>(
    '/api/game/sessions',
    { method: 'POST', body: JSON.stringify({ client_request_id: crypto.randomUUID() }) },
    token,
  );
  return { game: { token, sessionId: view.id }, view };
}

export interface ResumedGame {
  game: GameConnection;
  view: SessionView;
  playerName: string | null;
  givenNames: GivenNames;
}

/** Names the player gave things in the story, by key (app_name: the app). */
export type GivenNames = Partial<Record<GivenNameKey, string>>;
export type GivenNameKey = 'app_name';

async function withName(game: GameConnection, view: SessionView): Promise<ResumedGame> {
  const [{ player_name }, { given_names }] = await Promise.all([
    request<{ player_name: string | null }>(
      `/api/game/sessions/${game.sessionId}/player-name`,
      {},
      game.token,
    ),
    request<{ given_names: GivenNames }>(
      `/api/game/sessions/${game.sessionId}/given-names`,
      {},
      game.token,
    ).catch(() => ({ given_names: {} })),
  ]);
  return { game, view, playerName: player_name, givenNames: given_names };
}

/** 이어하기: the account's most recently played session, or null when there is none. */
export async function resumeLatest(): Promise<ResumedGame | null> {
  if (!storedGuest()) return null;
  const token = await guestToken();
  try {
    const view = await request<SessionView>('/api/game/sessions/latest', {}, token);
    return await withName({ token, sessionId: view.id }, view);
  } catch (error) {
    if (error instanceof GameApiError && error.status === 404) return null;
    throw error;
  }
}

/** A manual save as listed by GET /api/game/snapshots. */
export interface SaveSlot {
  id: string;
  saved_at: string;
  game_date: string;
  scene_title: string;
}

/** 저장: keep the current committed position. */
export function saveGame(game: GameConnection, revision: number): Promise<SaveSlot> {
  return request<SaveSlot>(
    `/api/game/sessions/${game.sessionId}/snapshots`,
    { method: 'POST', body: JSON.stringify({ revision }) },
    game.token,
  );
}

/** 불러오기 목록: newest first. */
export async function listSaves(): Promise<SaveSlot[]> {
  if (!storedGuest()) return [];
  const saves = await request<SaveSlot[]>('/api/game/snapshots', {}, await guestToken());
  return [...saves].sort((a, b) => b.saved_at.localeCompare(a.saved_at));
}

/** 저장 삭제: remove one manual save (played sessions stay). */
export async function deleteSave(saveId: string): Promise<void> {
  await request<void>(`/api/game/snapshots/${saveId}`, { method: 'DELETE' }, await guestToken());
}

/** Continue a save in a new session (the save itself stays untouched). */
export async function loadSave(saveId: string): Promise<ResumedGame> {
  const token = await guestToken();
  const view = await request<SessionView>(
    `/api/game/snapshots/${saveId}/restore`,
    { method: 'POST', body: JSON.stringify({ client_request_id: crypto.randomUUID() }) },
    token,
  );
  return withName({ token, sessionId: view.id }, view);
}

/** Move to the next beat; the server may run the Director and characters first. */
export function advanceGame(game: GameConnection, revision: number): Promise<SessionView> {
  return request<SessionView>(
    `/api/game/sessions/${game.sessionId}/advance`,
    { method: 'POST', body: JSON.stringify({ revision }) },
    game.token,
  );
}

/** Say one free chat line as 율 when the Director opened chat. */
export function chatGame(
  game: GameConnection,
  revision: number,
  text: string,
): Promise<SessionView> {
  return request<SessionView>(
    `/api/game/sessions/${game.sessionId}/chat`,
    { method: 'POST', body: JSON.stringify({ revision, text }) },
    game.token,
  );
}

/** Submit one of the offered choices. */
export function chooseGame(
  game: GameConnection,
  revision: number,
  choiceId: string,
): Promise<SessionView> {
  return request<SessionView>(
    `/api/game/sessions/${game.sessionId}/choices`,
    { method: 'POST', body: JSON.stringify({ revision, choice_id: choiceId }) },
    game.token,
  );
}

/** Save a name the player gave something (the app, ...); returns all names so far. */
export async function saveGivenName(
  game: GameConnection,
  key: GivenNameKey,
  name: string,
): Promise<GivenNames> {
  const { given_names } = await request<{ given_names: GivenNames }>(
    `/api/game/sessions/${game.sessionId}/given-names`,
    { method: 'PUT', body: JSON.stringify({ key, name }) },
    game.token,
  );
  return given_names;
}

/** Save the prologue display name; the server returns the normalized name. */
export async function savePlayerName(game: GameConnection, name: string): Promise<string> {
  const { player_name } = await request<{ player_name: string }>(
    `/api/game/sessions/${game.sessionId}/player-name`,
    { method: 'PUT', body: JSON.stringify({ name }) },
    game.token,
  );
  return player_name;
}

/** One model invocation in the operations log (no input or output text). */
export interface AgentCall {
  call_id: string;
  session_id: string;
  scene_id: string;
  agent: string;
  purpose: string;
  character_id: string | null;
  attempt: number;
  status: 'started' | 'succeeded' | 'failed';
  started_at: string;
  duration_ms: number | null;
  error_code: string | null;
}

export interface OpsSummary {
  agents: { agent: string; calls: number; failed: number; average_ms: number | null }[];
  calls: AgentCall[];
  recovery: {
    incidents: number;
    recovered_by_retry: number;
    recovered_by_interlude: number;
    escalated: number;
    success_rate: number | null;
    retry_rate: number | null;
    by_category: Record<string, number>;
    recent: {
      occurred_at: string;
      scope: string;
      category: string;
      outcome: string;
      attempts: number;
      detail: string;
    }[];
  };
  guard: {
    blocked: number;
    by_stage: Record<string, number>;
    by_rule: Record<string, number>;
    recent: { occurred_at: string; stage: string; rule: string; excerpt: string }[];
  };
  server: {
    started_at: string | null;
    starts: number;
    clean_stops: number;
    unclean_stops: number;
    resumed_after_restart: number;
    saved_sessions: number;
    last_saved_at: string | null;
    recent: { occurred_at: string; category: string; detail: string }[];
  };
}

/** 운영 로그: agent calls, AutoHealing results and guardrail blocks on this server. */
export function opsSummary(): Promise<OpsSummary> {
  return request<OpsSummary>('/api/ops/summary');
}

export interface AffectionView {
  session_id: string;
  heroines: {
    character_id: string;
    name: string;
    affection: number;
    stage: string;
    couple: boolean;
  }[];
  changes: {
    sequence: number;
    source: string;
    label: string;
    deltas: Record<string, number>;
    reason: string | null;
  }[];
}

/** The hidden scores of this browser's latest game, or null when it has none. */
export async function latestAffection(): Promise<AffectionView | null> {
  if (!storedGuest()) return null;
  const token = await guestToken();
  try {
    return await request<AffectionView>('/api/game/sessions/latest/affection', {}, token);
  } catch (error) {
    if (error instanceof GameApiError && error.status === 404) return null;
    throw error;
  }
}
