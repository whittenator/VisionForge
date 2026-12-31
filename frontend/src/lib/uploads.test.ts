import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { isVideo, sendVideo, useUploads } from './uploads';

const FILE = new File(['aaaabbbbcc'], 'gate.mp4', { type: 'video/mp4' });
let received = 0;
let parts: string[] = [];
let failures: (Response | Error)[] = [];

const video = () => ({ id: 'v', part_size: 4, parts: 3, received });
const answer = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  received = 0;
  parts = [];
  failures = [];
  vi.useFakeTimers();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit) => {
      if (init.method === 'POST') return answer(video(), 201);
      const failure = failures.shift();
      if (failure instanceof Error) throw failure;
      if (failure) return failure;
      expect(url).toBe(`/api/videos/v/parts/${received}`);
      parts.push(await (init.body as Blob).text());
      received += 1;
      return answer(video());
    }),
  );
});
afterEach(() => vi.useRealTimers());

const send = async () => {
  const changed = vi.fn();
  const sent = sendVideo('p', FILE, changed);
  await vi.runAllTimersAsync();
  await sent;
  expect(changed).toHaveBeenCalled();
  return renderHook(() => useUploads('p')).result.current;
};

it('sends a file in parts', async () => {
  expect(await send()).toEqual([]);
  expect(parts).toEqual(['aaaa', 'bbbb', 'cc']);
});

it('continues where the server says it stopped', async () => {
  received = 2;
  await send();
  expect(parts).toEqual(['cc']);
});

it('waits out interruptions', async () => {
  failures = [new TypeError('offline'), answer({}, 502), new TypeError('offline')];
  expect(await send()).toEqual([]);
  expect(parts).toEqual(['aaaa', 'bbbb', 'cc']);
});

it('stops at a refusal and says why', async () => {
  failures = [answer({ detail: 'This is not a video.' }, 422)];
  const [upload] = await send();
  expect(upload.error).toBe('This is not a video.');
  failures = [];
  expect(await send()).toEqual([]); // trying again clears the message
});

it('knows a video when it sees one', () => {
  expect(isVideo(new File([], 'a.MKV'))).toBe(true);
  expect(isVideo(new File([], 'a.png', { type: 'image/png' }))).toBe(false);
});
