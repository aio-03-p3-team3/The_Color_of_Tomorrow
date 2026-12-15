import type { Meta, StoryObj } from '@storybook/react-vite';
import { expect, fn } from 'storybook/test';
import { DialogueScreen } from './DialogueScreen';

const meta = {
  title: '게임/대화 화면',
  component: DialogueScreen,
  tags: ['autodocs'],
  parameters: {
    layout: 'fullscreen',
    docs: {
      description: {
        component: '프롤로그 대사와 내레이션, 자동 진행 및 대화 기록을 보여주는 게임 화면입니다.',
      },
    },
  },
  args: { initialLine: 3, animateText: false, onReturn: fn() },
  argTypes: {
    initialLine: {
      control: { type: 'number', min: 0 },
      description: '미리보기에서 표시할 첫 대사의 인덱스',
    },
    animateText: { control: 'boolean', description: '대사 글자를 순차적으로 표시' },
    onReturn: { control: false, description: '타이틀로 복귀할 때 호출하는 함수' },
    focusOnMount: { table: { disable: true } },
  },
} satisfies Meta<typeof DialogueScreen>;

type Story = StoryObj<typeof meta>;

// biome-ignore lint/style/noDefaultExport: Storybook reads the story metadata from the default export.
export default meta;

export const Default: Story = { name: '인물 대사' };

export const Narration: Story = {
  name: '내레이션',
  args: { initialLine: 0 },
};

export const Mobile: Story = {
  name: '모바일',
  args: { initialLine: 6 },
  globals: { viewport: { value: 'mobile2', isRotated: false } },
};

export const History: Story = {
  name: '키보드 진행과 대화 기록',
  play: async ({ canvas, userEvent }) => {
    canvas.getByRole('main').focus();
    await userEvent.keyboard('{Enter}');
    await expect(canvas.getByRole('status')).toHaveTextContent(
      '손님이라고 불러 준 건 네가 처음이네.',
    );

    const openHistory = canvas.getByRole('button', { name: '기록' });
    await userEvent.click(openHistory);
    const history = canvas.getByRole('dialog', { name: '대화 기록' });
    await expect(history).toBeVisible();
    await expect(history).toHaveTextContent('어서 오세요, 손님.');
    await userEvent.click(canvas.getByRole('button', { name: '대화 기록 닫기' }));
    await expect(history).not.toBeVisible();
    await expect(openHistory).toHaveFocus();
  },
};
