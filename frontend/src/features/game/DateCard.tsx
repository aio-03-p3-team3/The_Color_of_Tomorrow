import './DateCard.css';

const WEEKDAYS = ['일', '월', '화', '수', '목', '금', '토'];
/** The game's December takes place in 2026 (12월 5일 is a Saturday). */
const STORY_YEAR = 2026;

/** "12-05" → "12월 5일 (토)". */
export function dateLabel(date: string, year = STORY_YEAR) {
  const [month, day] = date.split('-').map(Number);
  if (!month || !day) return date;
  const weekday = WEEKDAYS[new Date(year, month - 1, day).getDay()];
  return `${month}월 ${day}일 (${weekday})`;
}

/**
 * A short full-screen card when the story moves to a new day. It closes by itself after
 * about a second; a click (or Space/Enter, handled by the screen) closes it at once.
 */
export function DateCard({ date, onDone }: { date: string; onDone: () => void }) {
  return (
    <button
      type="button"
      className="date-card"
      onClick={onDone}
      aria-label={`${dateLabel(date)}, 넘기기`}
    >
      <span className="date-card__label">{dateLabel(date)}</span>
    </button>
  );
}
