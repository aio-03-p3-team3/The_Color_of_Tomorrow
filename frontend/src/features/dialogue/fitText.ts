/**
 * Splits a line into pages that each fit the fixed dialogue box, so long text is read
 * page by page with Space instead of scrolling. Measures with a hidden copy of the text
 * inside the box's own text area, so font size and width always match what is shown.
 * Returns the text unsplit when the box cannot be measured (not mounted, or a test DOM).
 */
export function fitPages(text: string, area: HTMLElement | null | undefined): string[] {
  if (!area || area.clientHeight === 0) return [text];
  const limit = area.clientHeight;
  const probe = document.createElement('p');
  probe.setAttribute('aria-hidden', 'true');
  probe.style.visibility = 'hidden';
  probe.style.gridArea = '1 / 1';
  probe.style.margin = '0';
  area.appendChild(probe);
  const fits = (candidate: string) => {
    probe.textContent = candidate;
    return probe.offsetHeight <= limit;
  };
  try {
    if (fits(text)) return [text];
    const pages: string[] = [];
    let current = '';
    for (const word of text.split(/\s+/).filter(Boolean)) {
      const candidate = current ? `${current} ${word}` : word;
      if (fits(candidate)) {
        current = candidate;
      } else if (current) {
        pages.push(current);
        current = word;
      } else {
        // A single word longer than the box still gets its own page.
        pages.push(word);
      }
    }
    if (current) pages.push(current);
    return pages.length > 0 ? pages : [text];
  } finally {
    probe.remove();
  }
}
