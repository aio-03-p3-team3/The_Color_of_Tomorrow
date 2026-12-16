import './PlaceCard.css';

interface PlaceCardProps {
  text: string;
  visibleText: string;
}

/** Where and when a scene happens, printed apart from narration and spoken lines. */
export function PlaceCard({ text, visibleText }: PlaceCardProps) {
  return (
    <div className="place-card" aria-hidden="true">
      <span className="place-card__rule" />
      <div className="place-card__text">
        <span className="place-card__measure">{text}</span>
        <p>{visibleText}</p>
      </div>
      <span className="place-card__rule" />
    </div>
  );
}
