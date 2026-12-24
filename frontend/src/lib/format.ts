import type { Role, Task } from './types';

export const TASKS: Record<Task, { name: string; help: string }> = {
  detect: { name: 'Find objects', help: 'Draw boxes. The model finds things and where they are.' },
  segment: {
    name: 'Outline objects',
    help: 'Draw outlines. The model finds the exact shape of things.',
  },
  classify: {
    name: 'Sort whole images',
    help: 'Pick one class per image. The model says what an image shows.',
  },
};

export const ROLES: Record<Role, { name: string; help: string }> = {
  viewer: { name: 'Viewer', help: 'Can look at everything' },
  annotator: { name: 'Annotator', help: 'Can also label images' },
  developer: { name: 'Developer', help: 'Can also manage projects and train models' },
  admin: { name: 'Administrator', help: 'Can also manage people and workers' },
};

export const SIZES: Record<string, { name: string; help: string }> = {
  fast: { name: 'Fast', help: 'Trains and runs quickest. Good for a first try.' },
  balanced: { name: 'Balanced', help: 'More accurate and still quick to run.' },
  accurate: { name: 'Accurate', help: 'The best results. Slowest, and needs more GPU memory.' },
};

export const percent = (value: number) => `${Math.round(value * 100)}%`;

export const plural = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString()} ${n === 1 ? one : many}`;

export function bytes(value: number): string {
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let n = value;
  let unit = 0;
  while (n >= 1000 && unit < units.length - 1) {
    n /= 1024;
    unit += 1;
  }
  return `${n < 10 && unit > 0 ? n.toFixed(1) : Math.round(n)} ${units[unit]}`;
}

export function ago(iso: string | null, now = Date.now()): string {
  if (!iso) return 'never';
  const seconds = Math.max(0, (now - new Date(iso).getTime()) / 1000);
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${plural(Math.floor(seconds / 60), 'minute')} ago`;
  if (seconds < 86400) return `${plural(Math.floor(seconds / 3600), 'hour')} ago`;
  if (seconds < 30 * 86400) return `${plural(Math.floor(seconds / 86400), 'day')} ago`;
  return new Date(iso).toLocaleDateString();
}

export function duration(from: string | null, to: string | null, now = Date.now()): string {
  if (!from) return '';
  const total = Math.max(
    0,
    ((to ? new Date(to).getTime() : now) - new Date(from).getTime()) / 1000,
  );
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  if (hours) return `${hours} h ${minutes} min`;
  if (minutes) return `${minutes} min`;
  return `${Math.floor(total)} s`;
}
