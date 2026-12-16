/**
 * Splits a line into pages that each fit the fixed dialogue box, so long text is read
 * page by page with Space instead of scrolling. Measures with a hidden copy of the text
 * inside the box's own text area, so font size and width always match what is shown.
 * Pages break between sentences when they can, and between words only inside a sentence
 * too long for one page. Returns the text unsplit when the box cannot be measured.
 */
export function fitPages(text: string, area: HTMLElement | null | undefined): string[] {
  if (!area || area.clientHeight === 0) return [text];
  const limit = area.clientHeight;
  const probe = document.createElement('p');
  probe.setAttribute('aria-hidden', 'true');
  probe.style.visibility = 'hidden';
  probe.style.gridArea = '1 / 1';
  // Measure the probe's own text: stretched to the grid row it would take the height of
  // whatever else is in the box (the full line), and then nothing would ever fit.
  probe.style.alignSelf = 'start';
  probe.style.margin = '0';
  area.appendChild(probe);
  const fits = (candidate: string) => {
    probe.textContent = candidate;
    return probe.offsetHeight <= limit;
  };
  try {
    if (fits(text)) return [text];
    const pages = pack(sentencesOf(text), fits, (sentence) => pack(wordsOf(sentence), fits));
    return pages.length > 0 ? pages : [text];
  } finally {
    probe.remove();
  }
}

function sentencesOf(text: string) {
  return text.split(/(?<=[.!?…])\s+/).filter(Boolean);
}

function wordsOf(text: string) {
  return text.split(/\s+/).filter(Boolean);
}

/** Put as many pieces on each page as fit; a piece too long alone goes to `tooLong`. */
function pack(
  pieces: string[],
  fits: (candidate: string) => boolean,
  tooLong: (piece: string) => string[] = (piece) => [piece],
) {
  const pages: string[] = [];
  let current = '';
  for (const piece of pieces) {
    const candidate = current ? `${current} ${piece}` : piece;
    if (fits(candidate)) {
      current = candidate;
      continue;
    }
    if (current) pages.push(current);
    current = '';
    if (fits(piece)) {
      current = piece;
    } else {
      const parts = tooLong(piece);
      current = parts.pop() ?? '';
      pages.push(...parts);
    }
  }
  if (current) pages.push(current);
  return pages;
}
