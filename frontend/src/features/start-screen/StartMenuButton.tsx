import type { ReactNode } from 'react';
import { FolderOpen, LogOut, type LucideIcon, Play, Settings } from 'lucide-react';
import './StartMenuButton.css';

type MenuIcon = 'play' | 'folder' | 'settings' | 'exit';

interface StartMenuButtonProps {
  children: ReactNode;
  icon: MenuIcon;
  emphasized?: boolean;
  onClick: () => void;
}

const icons: Record<MenuIcon, LucideIcon> = {
  play: Play,
  folder: FolderOpen,
  settings: Settings,
  exit: LogOut,
};

export function StartMenuButton({
  children,
  icon,
  emphasized = false,
  onClick,
}: StartMenuButtonProps) {
  const Icon = icons[icon];

  return (
    <button
      className={`start-menu-button${emphasized ? ' start-menu-button--emphasized' : ''}`}
      type="button"
      onClick={onClick}
    >
      <Icon className="start-menu-button__icon" aria-hidden="true" strokeWidth={1.8} />
      <span>{children}</span>
    </button>
  );
}
