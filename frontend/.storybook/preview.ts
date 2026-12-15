import type { Preview } from '@storybook/react-vite';
import { MINIMAL_VIEWPORTS } from 'storybook/viewport';
import '../src/index.css';

const preview: Preview = {
  parameters: {
    a11y: { test: 'error' },
    viewport: { options: MINIMAL_VIEWPORTS },
  },
};

export default preview;
