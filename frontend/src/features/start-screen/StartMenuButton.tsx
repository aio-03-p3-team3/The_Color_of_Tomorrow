import {
  Activity,
  Bookmark,
  FolderOpen,
  type LucideIcon,
  Play,
  Power,
  Settings,
} from 'lucide-react';
import type { ReactNode } from 'react';
import './StartMenuButton.css';

type MenuIcon = 'play' | 'folder' | 'load' | 'settings' | 'logs' | 'exit';

interface StartMenuButtonProps {
  children: ReactNode;
  icon: MenuIcon;
  emphasized?: boolean;
  onClick: () => void;
}

const icons: Record<MenuIcon, LucideIcon> = {
  play: Play,
  folder: FolderOpen,
  load: Bookmark,
  settings: Settings,
  logs: Activity,
  exit: Power,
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
