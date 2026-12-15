import { useState } from 'react';
import { DialogueScreen } from './features/dialogue/DialogueScreen';
import { StartScreen } from './features/start-screen/StartScreen';

export function App() {
  const [playing, setPlaying] = useState(false);

  return playing ? (
    <DialogueScreen focusOnMount onReturn={() => setPlaying(false)} />
  ) : (
    <StartScreen onStart={() => setPlaying(true)} />
  );
}
