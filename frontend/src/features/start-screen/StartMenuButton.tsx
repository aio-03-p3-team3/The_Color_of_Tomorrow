import type { ReactNode } from 'react';

type MenuIcon = 'play' | 'folder' | 'settings' | 'exit';

interface StartMenuButtonProps {
  children: ReactNode;
  icon: MenuIcon;
  emphasized?: boolean;
  onClick: () => void;
}

const iconPaths: Record<MenuIcon, ReactNode> = {
  play: <path d="m9 6 10 6-10 6z" fill="currentColor" stroke="none" />,
  folder: <path d="M3.5 6.5h6l2 2h9v9h-17z" />,
  settings: <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-1.8 1.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5v.2h-2.6v-.2a1.7 1.7 0 0 0-1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1-1.8-1.8.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H6v-2.6h.2a1.7 1.7 0 0 0 1.5-1 1.7 1.7 0 0 0-.3-1.9l-.1-.1 1.8-1.8.1.1a1.7 1.7 0 0 0 1.9.3 1.7 1.7 0 0 0 1-1.5V6h2.6v.2a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1 1.8 1.8-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.5 1h.2v2.6h-.2a1.7 1.7 0 0 0-1.5.3z" /></>,
  exit: <><path d="M10 5H5v14h5M14 8l4 4-4 4M8 12h10" /></>,
};

export function StartMenuButton({ children, icon, emphasized = false, onClick }: StartMenuButtonProps) {
  return (
    <button
      className={`start-menu-button${emphasized ? ' start-menu-button--emphasized' : ''}`}
      type="button"
      onClick={onClick}
    >
      <svg className="start-menu-button__icon" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
        {iconPaths[icon]}
      </svg>
      <span>{children}</span>
    </button>
  );
}
