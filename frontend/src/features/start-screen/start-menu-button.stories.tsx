import type { Meta, StoryObj } from '@storybook/react-vite';
import { expect, fn } from 'storybook/test';
import { StartMenuButton } from './StartMenuButton';

const meta = {
  title: '게임/메뉴 버튼',
  component: StartMenuButton,
  tags: ['autodocs'],
  parameters: {
    layout: 'centered',
    docs: {
      description: {
        component: '시작 메뉴의 선택 항목입니다. 메뉴의 주 동작에만 강조 스타일을 사용합니다.',
      },
    },
  },
  args: { children: '이어하기', icon: 'folder', emphasized: false, onClick: fn() },
  argTypes: {
    children: { control: 'text', description: '버튼에 표시되고 보조 기술에서 읽히는 라벨' },
    icon: {
      control: 'select',
      options: ['play', 'folder', 'settings', 'exit'],
      description: '메뉴 항목의 장식 아이콘',
    },
    emphasized: { control: 'boolean', description: '메뉴의 주 동작을 강조' },
    onClick: { control: false, description: '버튼을 활성화했을 때 호출하는 함수' },
  },
} satisfies Meta<typeof StartMenuButton>;

type Story = StoryObj<typeof meta>;

// biome-ignore lint/style/noDefaultExport: Storybook reads the story metadata from the default export.
export default meta;

export const Default: Story = { name: '기본' };

export const Emphasized: Story = {
  name: '강조',
  args: { children: '시작하기', icon: 'play', emphasized: true },
};

export const KeyboardActivation: Story = {
  name: '키보드 활성화',
  play: async ({ args, canvas, userEvent }) => {
    const button = canvas.getByRole('button', { name: String(args.children) });

    await userEvent.tab();
    await expect(button).toHaveFocus();
    await userEvent.keyboard(' ');
    await expect(args.onClick).toHaveBeenCalledTimes(1);
  },
};
