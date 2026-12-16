// Rebuild the character list in public/assets/catalog.json from the image folders, and the
// server's wardrobe (backend/app/content/wardrobe.json) so a new outfit folder becomes wearable.
// Folder rule: characters/<folder>/<outfit>/<expression>.<ext>, e.g. prince/business_suit/smile.png.
// Fields you add to an outfit entry (such as "tags": ["정장"]) are kept. Outfits without tags get
// tags from their name on the server (outfits.json name_tags).
import { existsSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { extname, join } from 'node:path';

const assets = new URL('../public/assets/', import.meta.url).pathname;
const root = join(assets, 'characters');
const catalogPath = join(assets, 'catalog.json');
const wardrobePath = new URL('../../backend/app/content/wardrobe.json', import.meta.url).pathname;
const images = new Set(['.jpg', '.jpeg', '.png', '.webp', '.avif']);
// The server calls the prince "player".
const serverIds = { prince: 'player' };

const dirs = (dir) =>
  readdirSync(dir, { withFileTypes: true })
    .filter((entry) => entry.isDirectory() && !entry.name.startsWith('.'))
    .map((entry) => entry.name)
    .sort();

const catalog = JSON.parse(readFileSync(catalogPath, 'utf8'));
const existing = catalog.character ?? [];
// A folder keeps the character id it already has in the catalog (jinyoung/ is minjae).
const folderOf = (entry) =>
  entry.outfits.flatMap((outfit) => outfit.expressions).at(0)?.path.split('/')[1] ??
  entry.character_id;
const byFolder = new Map(existing.map((entry) => [folderOf(entry), entry]));

const characters = dirs(root).map((folder) => {
  const kept = byFolder.get(folder);
  const keptOutfits = new Map((kept?.outfits ?? []).map((outfit) => [outfit.outfit, outfit]));
  const outfits = dirs(join(root, folder))
    .map((name) => {
      const files = readdirSync(join(root, folder, name))
        .filter((file) => images.has(extname(file).toLowerCase()))
        .sort();
      if (files.length === 0) return undefined;
      const old = keptOutfits.get(name);
      const order = (old?.expressions ?? []).map((image) => image.path);
      const expressions = files
        .map((file) => ({
          expression: file.replace(/\.[^.]+$/, ''),
          path: `characters/${folder}/${name}/${file}`,
        }))
        .sort((a, b) => {
          const rank = (path) => (order.includes(path) ? order.indexOf(path) : order.length);
          return rank(a.path) - rank(b.path);
        });
      return { ...old, outfit: name, expressions };
    })
    .filter(Boolean)
    .sort((a, b) => {
      const names = [...keptOutfits.keys()];
      const rank = (outfit) =>
        names.includes(outfit.outfit) ? names.indexOf(outfit.outfit) : names.length;
      return rank(a) - rank(b);
    });
  return { ...kept, character_id: kept?.character_id ?? folder, outfits };
});
const order = existing.map((entry) => entry.character_id);
characters.sort((a, b) => {
  const rank = (entry) =>
    order.includes(entry.character_id) ? order.indexOf(entry.character_id) : order.length;
  return rank(a) - rank(b);
});
catalog.character = characters;
writeFileSync(catalogPath, `${JSON.stringify(catalog, null, 2)}\n`);

const wardrobe = Object.fromEntries(
  characters.map((entry) => [
    serverIds[entry.character_id] ?? entry.character_id,
    Object.fromEntries(entry.outfits.map((outfit) => [outfit.outfit, outfit.tags ?? []])),
  ]),
);
if (existsSync(join(wardrobePath, '..'))) {
  writeFileSync(wardrobePath, `${JSON.stringify(wardrobe, null, 2)}\n`);
}
console.log(
  `characters: ${characters.map((entry) => `${entry.character_id}(${entry.outfits.length})`).join(', ')}`,
);
