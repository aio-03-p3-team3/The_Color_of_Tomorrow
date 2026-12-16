import './NarrationBand.css';

interface NarrationBandProps {
  text: string;
  visibleText: string;
}

/** Narration is shown apart from spoken lines, as a caption over the scene. */
export function NarrationBand({ text, visibleText }: NarrationBandProps) {
  return (
    <div className="narration-band" aria-hidden="true">
      <div className="narration-band__text">
        <span className="narration-band__measure">{text}</span>
        <p>{visibleText}</p>
      </div>
    </div>
  );
}
