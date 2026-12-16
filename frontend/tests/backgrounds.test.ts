import { expect, it } from 'vitest';
import {
  type Background,
  parseBackgroundId,
  resolveBackground,
} from '../src/features/dialogue/backgrounds';

const backgrounds: Background[] = [
  { background_id: 'cafe_023', location: 'cafe', time: 'evening', path: 'cafe.webp' },
  { background_id: 'playground_day', location: 'playground', time: 'day', path: 'p-day.jpg' },
  { background_id: 'playground_night', location: 'playground', time: 'night', path: 'p-night.jpg' },
  {
    background_id: 'cherry_meadow_morning',
    location: 'cherry_meadow',
    time: 'morning',
    season: 'spring',
    path: 'cherry.jpg',
  },
];

it('reads place, time and weather from a file name', () => {
  expect(parseBackgroundId('tree_lined_rail_crossing_day')).toEqual({
    location: 'tree_lined_rail_crossing',
    time: 'day',
    weather: undefined,
  });
  expect(parseBackgroundId('palace_street_night_snow_02')).toEqual({
    location: 'palace_street',
    time: 'night',
    weather: 'snow',
  });
  expect(parseBackgroundId('riverside_evening_snow')).toEqual({
    location: 'riverside',
    time: 'evening',
    weather: 'snow',
  });
});

it('prefers the exact id, then the same place and time, then the same place', () => {
  expect(resolveBackground('playground_night', backgrounds).path).toBe('p-night.jpg');
  expect(resolveBackground('playground_night_snow', backgrounds).path).toBe('p-night.jpg');
  expect(resolveBackground('playground_evening', backgrounds).path).toBe('p-day.jpg');
});

it('borrows a winter background with the same time when the place is missing', () => {
  expect(resolveBackground('classroom_day', backgrounds).path).toBe('p-day.jpg');
});

it('falls back to the default background for unknown or missing ids', () => {
  expect(resolveBackground('palace_office_morning', backgrounds).path).toBe('cafe.webp');
  expect(resolveBackground(undefined, backgrounds).path).toBe('cafe.webp');
});
