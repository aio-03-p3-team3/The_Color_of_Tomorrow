import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { App } from '../src/App.tsx';

afterEach(cleanup);

it('renders the game title as the main heading', () => {
  render(<App />);

  expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('The Color of Tomorrow');
});
