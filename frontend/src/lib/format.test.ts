import { expect, it } from 'vitest';
import { ticks } from '../components/LineChart';
import { ago, bytes, duration, plural } from './format';

const now = new Date('2026-01-10T12:00:00Z').getTime();

it('writes times the way people say them', () => {
  expect(ago(null)).toBe('never');
  expect(ago('2026-01-10T11:59:30Z', now)).toBe('just now');
  expect(ago('2026-01-10T11:59:00Z', now)).toBe('1 minute ago');
  expect(ago('2026-01-08T11:00:00Z', now)).toBe('2 days ago');
  expect(duration('2026-01-10T10:30:00Z', null, now)).toBe('1 h 30 min');
  expect(duration('2026-01-10T11:59:18Z', null, now)).toBe('42 s');
});

it('writes amounts', () => {
  expect(bytes(0)).toBe('0 B');
  expect(bytes(1536)).toBe('1.5 KB');
  expect(bytes(16 * 1024 ** 3)).toBe('16 GB');
  expect(plural(1, 'image')).toBe('1 image');
  expect(plural(1200, 'image')).toBe(`${(1200).toLocaleString()} images`);
});

it('picks round numbers for chart grids', () => {
  expect(ticks(0, 0.93)).toEqual([0, 0.5, 1]);
  expect(ticks(0, 100)).toEqual([0, 50, 100]);
  expect(ticks(0, 7).at(-1)).toBeGreaterThanOrEqual(7);
});
