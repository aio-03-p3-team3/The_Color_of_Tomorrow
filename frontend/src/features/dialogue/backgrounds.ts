import catalog from '../../../public/assets/catalog.json';

export interface Background {
  background_id: string;
  location: string;
  time?: string;
  weather?: string;
  season?: string;
  path: string;
}

const times = new Set(['morning', 'day', 'evening', 'night']);
const weathers = new Set(['clear', 'snow', 'rain']);

export const DEFAULT_BACKGROUND_ID = 'cafe_023';

/** Split `<place>_<time>[_<weather>][_<number>]` the same way the catalog script names files. */
export function parseBackgroundId(id: string) {
  const parts = id.toLowerCase().split('_');
  if (/^\d+$/.test(parts.at(-1) ?? '')) parts.pop();
  const weather = weathers.has(parts.at(-1) ?? '') ? parts.pop() : undefined;
  const time = times.has(parts.at(-1) ?? '') ? parts.pop() : undefined;
  return { location: parts.join('_'), time, weather };
}

/**
 * Pick a background for a requested id such as `classroom_day`.
 * Order: exact id → same place and time → same place → same time in winter → default.
 * The story runs in December, so entries tagged with another season are skipped by time.
 */
export function resolveBackground(
  requested: string | undefined,
  backgrounds: readonly Background[] = catalog.background,
): Background {
  const fallback =
    backgrounds.find((entry) => entry.background_id === DEFAULT_BACKGROUND_ID) ?? backgrounds[0];
  if (!requested) return fallback;
  const exact = backgrounds.find((entry) => entry.background_id === requested);
  if (exact) return exact;
  const { location, time } = parseBackgroundId(requested);
  const samePlace = backgrounds.filter((entry) => entry.location === location);
  const sameTime = backgrounds.filter(
    (entry) => entry.time === time && (entry.season ?? 'winter') === 'winter',
  );
  return samePlace.find((entry) => entry.time === time) ?? samePlace[0] ?? sameTime[0] ?? fallback;
}
