import { useState } from 'react';
import background from '../../assets/cherry-blossom-palace-background.png';
import logo from '../../assets/title-logo.png';
import { StartMenuButton } from './StartMenuButton';
import './StartScreen.css';

const menuItems = [
  { label: '처음부터', icon: 'play' },
  { label: '이어하기', icon: 'folder', message: '이어할 기록이 없습니다.' },
  { label: '불러오기', icon: 'load', message: '불러올 저장 기록이 없습니다.' },
  { label: '운영 로그', icon: 'logs', message: '운영 로그를 열지 못했습니다.' },
  { label: '게임 종료', icon: 'exit', message: '게임을 종료하려면 이 창을 닫아 주세요.' },
] as const;

interface StartScreenProps {
  /** 처음부터: may resolve to a message, e.g. when the game server cannot be reached. */
  onStart: () => unknown;
  /** 이어하기: resolves to a message to show when there is nothing to continue. */
  onResume?: () => Promise<string | undefined>;
  /** 불러오기: opens the save list, or resolves to a message when there are no saves. */
  onLoad?: () => Promise<string | undefined>;
  /** 운영 로그: opens the operations screen (agent calls, recovery, guardrails, reports). */
  onOps?: () => Promise<string | undefined>;
}

export function StartScreen({ onStart, onResume, onLoad, onOps }: StartScreenProps) {
  const [message, setMessage] = useState('');
  const handlers: Partial<Record<string, () => Promise<string | undefined>>> = {
    이어하기: onResume,
    불러오기: onLoad,
    '운영 로그': onOps,
  };

  async function select(label: string, fallback: string) {
    const handler = handlers[label];
    if (!handler) {
      setMessage(fallback);
      return;
    }
    setMessage('');
    setMessage((await handler()) ?? '');
  }

  return (
    <main
      className="start-screen"
      aria-label="황태자 전하의 고백공격은 자동 재시도 됩니다 시작 화면"
    >
      <div className="start-screen__stage">
        <img
          className="start-screen__background"
          src={background}
          alt=""
          width={2560}
          height={1440}
        />
        <div className="start-screen__veil" aria-hidden="true" />
        <img
          className="start-screen__logo"
          src={logo}
          alt="황태자 전하의 고백공격은 자동 재시도 됩니다"
          width={1536}
          height={1024}
        />
        <section className="start-screen__content" aria-label="게임 시작 메뉴">
          <nav className="start-screen__menu" aria-label="시작 화면 메뉴">
            {menuItems.map((item, index) => (
              <StartMenuButton
                key={item.label}
                icon={item.icon}
                emphasized={index === 0}
                onClick={
                  'message' in item
                    ? () => select(item.label, item.message)
                    : async () => {
                        setMessage('');
                        const result = await onStart();
                        setMessage(typeof result === 'string' ? result : '');
                      }
                }
              >
                {item.label}
              </StartMenuButton>
            ))}
          </nav>
          <p className="start-screen__message" role="status">
            {message}
          </p>
        </section>
      </div>
    </main>
  );
}
