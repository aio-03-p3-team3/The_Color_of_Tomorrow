import { useState } from 'react';
import background from '../../assets/cherry-blossom-palace-background.png';
import logo from '../../assets/title-logo.png';
import { StartMenuButton } from './StartMenuButton';
import './StartScreen.css';

const menuItems = [
  { label: '시작하기', icon: 'play' },
  { label: '이어하기', icon: 'folder' },
  { label: '설정', icon: 'settings' },
  { label: '나가기', icon: 'exit' },
] as const;

export function StartScreen() {
  const [message, setMessage] = useState('');

  function handleMenu(label: string) {
    const messages: Record<string, string> = {
      시작하기: '새로운 이야기를 시작합니다.',
      이어하기: '이어할 기록이 없습니다.',
      설정: '설정 화면은 다음 단계에서 연결됩니다.',
      나가기: '나가려면 이 창을 닫아 주세요.',
    };
    setMessage(messages[label]);
  }

  return (
    <main
      className="start-screen"
      aria-label="황태자 전하의 고백공격은 자동 재시도 됩니다 시작 화면"
    >
      <img
        className="start-screen__background"
        src={background}
        alt=""
        width={2560}
        height={1440}
      />
      <div className="start-screen__veil" aria-hidden="true" />
      <section className="start-screen__content" aria-label="게임 시작 메뉴">
        <img
          className="start-screen__logo"
          src={logo}
          alt="황태자 전하의 고백공격은 자동 재시도 됩니다"
          width={1536}
          height={1024}
        />
        <nav className="start-screen__menu" aria-label="시작 화면 메뉴">
          {menuItems.map((item, index) => (
            <StartMenuButton
              key={item.label}
              icon={item.icon}
              emphasized={index === 0}
              onClick={() => handleMenu(item.label)}
            >
              {item.label}
            </StartMenuButton>
          ))}
        </nav>
        <p className="start-screen__message" role="status">
          {message}
        </p>
      </section>
    </main>
  );
}
