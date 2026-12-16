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

// Particles that change with the last syllable: [after a final consonant, after a vowel].
const PAIRED: Record<string, [string, string]> = {
  이랑: ['이랑', '랑'],
  랑: ['이랑', '랑'],
  으로: ['으로', '로'],
  로: ['으로', '로'],
  은: ['은', '는'],
  는: ['은', '는'],
  이: ['이', '가'],
  가: ['이', '가'],
  을: ['을', '를'],
  를: ['을', '를'],
  과: ['과', '와'],
  와: ['과', '와'],
  아: ['아', '야'],
  야: ['아', '야'],
};
const FIXED = ['에게서', '에게', '한테', '까지', '보다', '처럼', '의', '도', '만', '께'];
const PARTICLES = [...Object.keys(PAIRED), ...FIXED].sort((a, b) => b.length - a.length);
// A particle only when the word ends there (so 이에요, 은요 stay as written).
const PARTICLE = `(?:(${PARTICLES.join('|')})(?![가-힣]))?`;

/** The particle that fits after `name` (하준은, 민지는, 하준으로, 민지로, 율로). */
function particle(name: string, written: string | undefined) {
  if (!written) return '';
  const pair = PAIRED[written];
  if (!pair) return written;
  const code = name.charCodeAt(name.length - 1) - 0xac00;
  if (code < 0 || code > 11171) return written;
  const final = code % 28;
  if (pair[0] === '으로') return final === 0 || final === 8 ? '로' : '으로';
  return final === 0 ? pair[1] : pair[0];
}

/** Fill the `{가명}` placeholder in a line, fixing the particle after it. */
export function withPlayerName(text: string, name: string) {
  return text.replace(
    new RegExp(`\\{가명\\}${PARTICLE}`, 'g'),
    (_, written) => name + particle(name, written),
  );
}

/**
 * Outside the palace and before the reveal nobody knows 율's real name: show the alias
 * wherever a line still says 율 (narration, a heroine's words), with fitting particles.
 */
export function hideRealName(text: string, name: string) {
  return text.replace(
    new RegExp(`(?<![가-힣])율${PARTICLE}(?![가-힣])`, 'g'),
    (_, written) => name + particle(name, written),
  );
}

/** Placeholders for things the player names in the story, with the name used until then. */
export const GIVEN_NAMES = {
  app_name: { placeholder: '{앱이름}', fallback: '한자리', label: '러닝 모임 신청 앱 이름' },
} as const;

const escapeRegExp = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Fill one given-name placeholder, fixing the particle after it (also after a closing quote). */
function withGivenName(text: string, placeholder: string, value: string) {
  return text.replace(
    new RegExp(`${escapeRegExp(placeholder)}([’'”"」』]?)${PARTICLE}`, 'g'),
    (_, quote: string, written: string | undefined) => value + quote + particle(value, written),
  );
}

/** Fill `{가명}` and the placeholders of things the player named (`{앱이름}`, ...). */
export function withNames(
  text: string,
  name: string,
  given: Partial<Record<string, string>> = {},
  alias = false,
) {
  let filled = withPlayerName(alias ? hideRealName(text, name) : text, name);
  for (const [key, { placeholder, fallback }] of Object.entries(GIVEN_NAMES))
    filled = withGivenName(filled, placeholder, given[key] ?? fallback);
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
