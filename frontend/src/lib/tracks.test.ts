import { describe, expect, it } from 'vitest';
import { boxAt, startTracks, tracksEditor, visible, type TracksAction } from './tracks';
import type { Box, Keyframe, Track } from './types';

const box = (x: number, w = 10): Box => ({ x, y: 5, w, h: 10 });
const key = (frame: number, b: Box | null): Keyframe => ({ frame, box: b, source: 'manual' });
const track = (number: number, ...keyframes: Keyframe[]): Track => ({
  number,
  class_id: 'cat',
  keyframes,
});
const run = (tracks: Track[], ...actions: TracksAction[]) =>
  actions.reduce(tracksEditor, startTracks(tracks));
const frames = (t: Track) => t.keyframes.map((k) => [k.frame, k.box?.x ?? null]);

describe('where an object is', () => {
  // The same cases as in backend/tests/test_videos.py.
  const moving = track(
    1,
    key(2, box(0)),
    key(6, box(40, 30)),
    key(8, null),
    key(10, box(5)),
    key(11, box(9)),
  );
  it.each([
    [0, null],
    [2, box(0)],
    [3, box(10, 15)],
    [6, box(40, 30)],
    [7, box(40, 30)],
    [8, null],
    [9, null],
    [10, box(5)],
    [11, box(9)],
    [500, box(9)],
  ])('frame %i', (frame, expected) => expect(boxAt(moving, frame)).toEqual(expected));

  it('knows when it can be seen', () =>
    expect(visible(moving, 20)).toEqual([
      [2, 7],
      [10, 19],
    ]));
});

describe('changing tracks', () => {
  const path = track(1, key(0, box(0)), key(10, box(100)));

  it('corrects one frame and keeps the rest', () => {
    const state = run([path], { type: 'box', number: 1, frame: 5, box: box(20) });
    expect(frames(state.tracks[0])).toEqual([
      [0, 0],
      [5, 20],
      [10, 100],
    ]);
    expect(tracksEditor(state, { type: 'undo' }).tracks).toEqual([path]);
    const back = run([path], { type: 'box', number: 1, frame: 5, box: box(20) }, { type: 'undo' });
    expect(tracksEditor(back, { type: 'redo' }).tracks).toEqual(state.tracks);
  });

  it('ends a track, and removes one that ends where it starts', () => {
    const ended = run([path], { type: 'end', number: 1, frame: 4 });
    expect(frames(ended.tracks[0])).toEqual([
      [0, 0],
      [3, 30],
      [4, null],
    ]);
    expect(run([path], { type: 'end', number: 1, frame: 0 }).tracks).toEqual([]);
  });

  it('splits without moving any box, and joins again', () => {
    const split = run([path], { type: 'split', number: 1, frame: 4 });
    const [a, b] = split.tracks;
    expect(split.selected).toBe(2);
    for (const f of [0, 3]) expect([boxAt(a, f), boxAt(b, f)]).toEqual([boxAt(path, f), null]);
    for (const f of [4, 7, 10]) expect([boxAt(a, f), boxAt(b, f)]).toEqual([null, boxAt(path, f)]);
    const joined = tracksEditor(split, { type: 'join', number: 2, other: 1 });
    expect(joined.tracks).toHaveLength(1);
    expect(joined.tracks[0].number).toBe(2);
    expect([0, 4, 10].map((f) => boxAt(joined.tracks[0], f)?.x)).toEqual([0, 40, 100]);
  });

  it('never leaves a track that starts with nothing', () => {
    const state = run([track(1, key(0, box(0)), key(3, null), key(6, box(9)))], {
      type: 'forget',
      number: 1,
      frame: 0,
    });
    expect(frames(state.tracks[0])).toEqual([[6, 9]]);
    expect(run(state.tracks, { type: 'forget', number: 1, frame: 6 }).tracks).toEqual([]);
  });

  it('gives new objects a new number, also after one was deleted', () => {
    const state = run(
      [path, track(7, key(0, box(1)))],
      { type: 'remove', number: 1 },
      { type: 'add', class_id: 'dog', frame: 3, box: box(50) },
    );
    expect(state.tracks.map((t) => t.number)).toEqual([7, 8]);
    expect(state.selected).toBe(8);
  });

  it('adds what the model found, except objects that are already there', () => {
    const same = { class_id: 'cat', keyframes: [key(0, box(1)), key(10, box(99)), key(12, null)] };
    const other = { class_id: 'cat', keyframes: [key(0, box(100)), key(10, box(0))] };
    const state = run([path], { type: 'found', tracks: [same, other] });
    expect(state.tracks.map((t) => t.number)).toEqual([1, 2]);
    expect(state.tracks[1].keyframes).toEqual(other.keyframes);
    expect(run([path], { type: 'found', tracks: [same] }).version).toBe(0);
  });
});
