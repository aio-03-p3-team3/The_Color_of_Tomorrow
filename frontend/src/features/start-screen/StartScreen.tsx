import { useId, useRef, useState } from 'react';
import background from '../../assets/prince-start-background.jpg';
import './StartScreen.css';

export function StartScreen() {
  const [playerName, setPlayerName] = useState('');
  const [message, setMessage] = useState('');
  const nameInput = useRef<HTMLInputElement>(null);
  const nameInputId = useId();

  function handleStart() {
    const name = playerName.trim();
    if (!name) {
      nameInput.current?.focus();
      setMessage('이름을 입력해 주세요.');
      return;
    }

    setMessage(`${name}님, 시작할 준비가 되었습니다.`);
  }

  return (
    <div className="prince-title-menu">
      <main className="stage" aria-label="황태자 전하의 고백공격은 자동 재시도 됩니다 시작 화면">
        <img
          className="art"
          src={background}
          alt="황금빛 조선풍 황실에서 곤룡포를 입고 서 있는 금발의 황태자"
          width={1672}
          height={941}
        />
        <header className="title-area">
          <p className="eyebrow">현대 황실 로맨스</p>
          <h1>
            황태자 전하의 고백공격은
            <br />
            자동 재시도 됩니다
          </h1>
        </header>
        <section className="menu-area" aria-label="게임 메뉴">
          <nav className="menu" aria-label="시작 화면 메뉴">
            <button type="button" onClick={handleStart}>
              시작
            </button>
            <button type="button" onClick={() => setMessage('이어할 기록이 없습니다.')}>
              이어하기
            </button>
            <button
              type="button"
              onClick={() => setMessage('설정 화면은 다음 단계에서 연결됩니다.')}
            >
              설정
            </button>
            <button type="button" onClick={() => setMessage('나가려면 이 창을 닫아 주세요.')}>
              나가기
            </button>
          </nav>
          <div className="name-field">
            <label htmlFor={nameInputId}>플레이어 이름</label>
            <input
              ref={nameInput}
              id={nameInputId}
              type="text"
              placeholder="이름을 입력하세요"
              autoComplete="off"
              maxLength={12}
              value={playerName}
              onChange={(event) => {
                setPlayerName(event.target.value);
                setMessage('');
              }}
            />
          </div>
          <p className="message" aria-live="polite">
            {message}
          </p>
        </section>
      </main>
    </div>
  );
}
