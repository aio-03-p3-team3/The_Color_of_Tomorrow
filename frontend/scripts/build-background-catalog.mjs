// Rebuild the background list in public/assets/catalog.json from the image files.
// File name rule: <place>_<time>[_<weather>][_<number>].<ext>, e.g. classroom_day_01.png.
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { extname, join, relative } from 'node:path';

const assets = new URL('../public/assets/', import.meta.url).pathname;
const root = join(assets, 'backgrounds');
const catalogPath = join(assets, 'catalog.json');
const images = new Set(['.jpg', '.jpeg', '.png', '.webp', '.avif']);
const times = new Set(['morning', 'day', 'evening', 'night']);
const weathers = new Set(['clear', 'snow', 'rain']);

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    return entry.isDirectory() ? files(path) : [path];
  });
}

function parseName(stem) {
  const parts = stem.toLowerCase().split('_');
  if (/^\d+$/.test(parts.at(-1))) parts.pop();
  const weather = weathers.has(parts.at(-1)) ? parts.pop() : undefined;
  const time = times.has(parts.at(-1)) ? parts.pop() : undefined;
  return { location: parts.join('_'), time, weather };
}

const catalog = JSON.parse(readFileSync(catalogPath, 'utf8'));
const existing = new Map(catalog.background.map((entry) => [entry.path, entry]));
catalog.background = files(root)
  .filter((path) => images.has(extname(path).toLowerCase()))
  .map((path) => relative(assets, path).split('\\').join('/'))
  .sort()
  .map((path) => {
    const kept = existing.get(path);
    if (kept) return kept;
    const stem = path.split('/').at(-1).replace(/\.[^.]+$/, '');
    const { location, time, weather } = parseName(stem);
    return {
      background_id: stem,
      location,
      ...(time && { time }),
      ...(weather && { weather }),
      path,
    };
  });
writeFileSync(catalogPath, `${JSON.stringify(catalog, null, 2)}\n`);
console.log(`backgrounds: ${catalog.background.length}`);
