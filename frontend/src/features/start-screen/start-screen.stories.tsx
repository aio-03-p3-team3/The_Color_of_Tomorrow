import type { Meta, StoryObj } from '@storybook/react-vite';
import { expect, fn } from 'storybook/test';
import { StartScreen } from './StartScreen';

const meta = {
  title: '게임/시작 화면',
  component: StartScreen,
  tags: ['autodocs'],
  args: { onStart: fn() },
  argTypes: { onStart: { control: false, description: '프롤로그를 열 때 호출하는 함수' } },
  parameters: {
    layout: 'fullscreen',
    docs: {
      description: {
        component: '게임 타이틀과 시작 메뉴를 표시합니다. 시작을 선택하면 프롤로그를 엽니다.',
      },
    },
  },
} satisfies Meta<typeof StartScreen>;

type Story = StoryObj<typeof meta>;

// biome-ignore lint/style/noDefaultExport: Storybook reads the story metadata from the default export.
export default meta;

export const Default: Story = { name: '기본' };

export const Mobile: Story = {
  name: '모바일',
  globals: { viewport: { value: 'mobile2', isRotated: false } },
};

export const MenuFeedback: Story = {
  name: '키보드 메뉴 선택',
  play: async ({ args, canvas, userEvent }) => {
    const startButton = canvas.getByRole('button', { name: '시작하기' });
    const resumeButton = canvas.getByRole('button', { name: '이어하기' });
    const status = canvas.getByRole('status');

    await userEvent.tab();
    await expect(startButton).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    await expect(args.onStart).toHaveBeenCalledTimes(1);

    await userEvent.tab();
    await expect(resumeButton).toHaveFocus();
    await userEvent.keyboard('{Enter}');
    await expect(status).toHaveTextContent('이어할 기록이 없습니다.');
  },
};
