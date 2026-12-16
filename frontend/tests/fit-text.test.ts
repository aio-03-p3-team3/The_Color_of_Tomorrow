import { afterEach, expect, it, vi } from 'vitest';
import { fitPages } from '../src/features/dialogue/fitText';

const LINE = 30;
const PER_LINE = 20;

afterEach(() => vi.restoreAllMocks());

/** A box three lines tall that already shows a five-line text in its grid row. */
function box() {
  const area = document.createElement('div');
  document.body.appendChild(area);
  vi.spyOn(area, 'clientHeight', 'get').mockReturnValue(LINE * 3);
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (
    this: HTMLElement,
  ) {
    // A stretched probe takes the row height of the longer text already in the box.
    if (this.style.alignSelf !== 'start') return LINE * 5;
    return Math.ceil((this.textContent ?? '').length / PER_LINE) * LINE;
  });
  return area;
}

it('splits a long line between sentences, several lines per page', () => {
  const text =
    '명단을 함께 관리하는 흐름이 좋아. 네가 핵심을 잘 잡아줘서 화면도 훨씬 선명해졌어. ' +
    '공책에 앱 이름 후보를 적어볼까? 우리 동갑이니까 편하게 말하자.';
  const pages = fitPages(text, box());
  expect(pages).toEqual([
    '명단을 함께 관리하는 흐름이 좋아. 네가 핵심을 잘 잡아줘서 화면도 훨씬 선명해졌어.',
    '공책에 앱 이름 후보를 적어볼까? 우리 동갑이니까 편하게 말하자.',
  ]);
});

it('breaks between words only inside a sentence too long for one page', () => {
  const sentence = Array.from({ length: 50 }, () => '말').join(' ');
  const pages = fitPages(sentence, box());
  expect(pages.length).toBe(2);
  expect(pages.join(' ')).toBe(sentence);
});
