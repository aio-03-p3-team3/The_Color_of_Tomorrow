/**
 * Splits narration into one sentence per page, so the box shows one thing at a time:
 * "07:10, 서림궁." then "화면에 … 남아 있다." Spoken lines stay whole.
 */
export function narrationPages(text: string): string[] {
  const pages = text
    .split(/(?<=[.!?])\s+/)
    .map((page) => page.trim())
    .filter(Boolean);
  return pages.length > 0 ? pages : [text];
}
