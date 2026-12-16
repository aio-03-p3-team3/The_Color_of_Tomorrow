import { describe, expect, it } from 'vitest';
import { hideRealName, withNames, withPlayerName } from '../src/features/dialogue/playerName';

it('fits particles to the alias', () => {
  expect(withPlayerName('{가명}은 웃었다.', '민지')).toBe('민지는 웃었다.');
  expect(withPlayerName('{가명}은 웃었다.', '하준')).toBe('하준은 웃었다.');
  expect(withPlayerName('{가명}으로 정했다.', '민지')).toBe('민지로 정했다.');
  expect(withPlayerName('{가명}입니다. {가명} 씨', '하준')).toBe('하준입니다. 하준 씨');
});

it('shows the alias instead of 율 outside the palace', () => {
  expect(hideRealName('율은 전단을 접었다. 율의 손목시계가 울린다.', '민지')).toBe(
    '민지는 전단을 접었다. 민지의 손목시계가 울린다.',
  );
  expect(hideRealName('율이 웃자 도희가 다가선다.', '민지')).toBe('민지가 웃자 도희가 다가선다.');
  expect(hideRealName('효율과 이율, 율동은 그대로.', '민지')).toBe('효율과 이율, 율동은 그대로.');
  expect(withNames('율과 {앱이름}', '하준', {}, true)).toBe('하준과 한자리');
  expect(withNames('율과 {앱이름}', '하준', {}, false)).toBe('율과 한자리');
});

describe('given names', () => {
  it('fits the particle to the name the player typed, also after a closing quote', () => {
    const line = '그날 율의 노트 첫 장에 ‘{앱이름}’이 적혔다.';
    expect(withNames(line, '하준', { app_name: '오빠달려' })).toBe(
      '그날 율의 노트 첫 장에 ‘오빠달려’가 적혔다.',
    );
    expect(withNames('{앱이름}을 열어 봐요.', '하준', { app_name: '한바퀴' })).toBe(
      '한바퀴를 열어 봐요.',
    );
    expect(withNames('{앱이름} 신청 화면', '하준', {})).toBe('한자리 신청 화면');
  });
});
