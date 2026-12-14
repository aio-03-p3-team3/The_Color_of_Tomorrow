import type { Meta, StoryObj } from '@storybook/react-vite';
import { StartScreen } from './StartScreen.tsx';

const meta = {
  title: '게임/시작 화면',
  component: StartScreen,
  parameters: { layout: 'fullscreen' },
} satisfies Meta<typeof StartScreen>;

// biome-ignore lint/style/noDefaultExport: Storybook reads the story metadata from the default export.
export default meta;

export const Default: StoryObj<typeof meta> = {};
