import { useEffect, useRef } from 'react';

const TEXT_FIELDS = 'input, select, textarea, [contenteditable]';

/**
 * Space and Enter read the next line wherever focus is: on the page body after a
 * button disappears (a choice, the name or chat line) or on a menu button that was
 * clicked earlier. Text fields and choice buttons keep their own keys.
 */
export function useAdvanceKeys(advance: () => void, blocked: () => boolean) {
  const handlers = useRef({ advance, blocked });
  handlers.current = { advance, blocked };

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.shiftKey || event.isComposing) return;
      const target = event.target instanceof Element ? event.target : null;
      if (target?.closest(`${TEXT_FIELDS}, dialog, [data-keep-keys]`)) return;
      if (handlers.current.blocked()) return;
      // Stop a focused menu button from being pressed again instead.
      event.preventDefault();
      if (!event.repeat) handlers.current.advance();
    }
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);
}
