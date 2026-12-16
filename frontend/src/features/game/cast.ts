import catalog from '../../../public/assets/catalog.json';

/** Display names for the server's character ids (설정집 기준). */
export const SPEAKER_NAMES: Record<string, string> = {
  player: '율',
  minjae: '진영',
  heroine_a: '서윤',
  heroine_b: '도희',
  heroine_c: '달리',
};

export const PLAYER_PORTRAIT = 'characters/prince/smart_casual/neutral.png';

export function speakerName(id: string | null | undefined) {
  if (!id) return undefined;
  return SPEAKER_NAMES[id] ?? id;
}

/** Display the new name in sessions pinned to an older published script. */
export function displaySecretaryName(text: string) {
  const particles: Record<string, string> = {
    이랑: '이랑',
    랑: '이랑',
    으로: '으로',
    로: '으로',
    는: '은',
    가: '이',
    를: '을',
    와: '과',
    야: '아',
  };
  return text.replace(
    /민재(이랑|랑|으로|로|는|가|를|와|야)?/g,
    (_, ending: string) => `진영${particles[ending] ?? ending ?? ''}`,
  );
}

interface CharacterEntry {
  character_id: string;
  outfits: { outfit: string; expressions: { expression: string; path: string }[] }[];
}

/**
 * Find a portrait for a character, expression and outfit in catalog.json.
 * Stays in the requested outfit (the server fixes it for the day): the expression there,
 * else that outfit's neutral, else its first image. Without an outfit it prefers `fallback`.
 * Returns undefined for characters without registered images.
 */
export function portraitPath(
  id: string,
  expression: string | undefined,
  outfit?: string,
  characters: readonly CharacterEntry[] = catalog.character,
  fallback = 'default',
): string | undefined {
  const entry = characters.find((item) => item.character_id === id);
  if (!entry) return undefined;
  const wanted = outfit ?? fallback;
  const worn = entry.outfits.find((item) => item.outfit === wanted);
  const pick = (images: readonly { expression: string; path: string }[]) =>
    images.find((image) => image.expression === expression)?.path ??
    images.find((image) => image.expression === 'neutral')?.path ??
    images[0]?.path;
  return (
    (worn && pick(worn.expressions)) ?? pick(entry.outfits.flatMap((item) => item.expressions))
  );
}

/** 율's portrait in the day's outfit (smart casual when the server sends none). */
export function princePortrait(expression: string | undefined, outfit?: string) {
  if (!expression && !outfit) return PLAYER_PORTRAIT;
  return (
    portraitPath('prince', expression, outfit, catalog.character, 'smart_casual') ?? PLAYER_PORTRAIT
  );
}
