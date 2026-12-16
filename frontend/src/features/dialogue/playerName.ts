// Same rules as the server (backend/app/main.py PlayerName).
export const DEFAULT_PLAYER_NAME = '강이준';
const REAL_NAME = '이율';
const PATTERN = /^[0-9A-Za-z가-힣 ]{1,12}$/;

/** Return the normalized name, or an error message to show under the input. */
export function checkPlayerName(value: string): { name: string } | { error: string } {
  const name = value.split(/\s+/).filter(Boolean).join(' ') || DEFAULT_PLAYER_NAME;
  if (!PATTERN.test(name))
    return { error: '한글, 영문, 숫자, 공백으로 12자까지 입력할 수 있어요.' };
  if (name.replaceAll(' ', '') === REAL_NAME) return { error: '본명과 같은 이름은 쓸 수 없어요.' };
  return { name };
}

/** Fill the `{가명}` placeholder in a line. */
export function withPlayerName(text: string, name: string) {
  return text.replaceAll('{가명}', name);
}

/** Placeholders for things the player names in the story, with the name used until then. */
export const GIVEN_NAMES = {
  app_name: { placeholder: '{앱이름}', fallback: '한자리', label: '앱 이름' },
} as const;

/** Fill `{가명}` and the placeholders of things the player named (`{앱이름}`, ...). */
export function withNames(text: string, name: string, given: Partial<Record<string, string>> = {}) {
  let filled = withPlayerName(text, name);
  for (const [key, { placeholder, fallback }] of Object.entries(GIVEN_NAMES))
    filled = filled.replaceAll(placeholder, given[key] ?? fallback);
  return filled;
}

/** Same rules as the server (backend/app/main.py GivenName): blank keeps the default. */
export function checkGivenName(
  value: string,
  fallback: string,
): { name: string } | { error: string } {
  const name = value.split(/\s+/).filter(Boolean).join(' ') || fallback;
  if (!PATTERN.test(name))
    return { error: '한글, 영문, 숫자, 공백으로 12자까지 입력할 수 있어요.' };
  return { name };
}
