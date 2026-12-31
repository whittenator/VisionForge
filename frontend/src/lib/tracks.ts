/**
 * Objects followed through a section of a video, without the looks.
 *
 * Boxes between two keyframes move in a straight line. The last one stays, until a keyframe without
 * a box says that the object is gone. `backend/src/app/services/tracks.py` follows the same rules.
 */
import type { Box, Keyframe, Track } from './types';

const HISTORY = 100;
const round = (v: number) => Math.round(v * 100) / 100;

export function boxAt({ keyframes }: Track, frame: number): Box | null {
  const next = keyframes.findIndex((k) => k.frame > frame);
  const before = keyframes.at(next === -1 ? -1 : next - 1);
  if (next === 0 || !before?.box) return null;
  const after = next === -1 ? null : keyframes[next];
  if (!after?.box) return before.box;
  const part = (frame - before.frame) / (after.frame - before.frame);
  const [a, b] = [before.box, after.box];
  const mix = (from: number, to: number) => round(from + (to - from) * part);
  return { x: mix(a.x, b.x), y: mix(a.y, b.y), w: mix(a.w, b.w), h: mix(a.h, b.h) };
}

/** The parts of the section in which the object is there: [first, last] frames. */
export function visible({ keyframes }: Track, frames: number): [number, number][] {
  const parts: [number, number][] = [];
  let start: number | null = null;
  for (const k of keyframes) {
    if (k.box) start ??= k.frame;
    else if (start !== null) {
      parts.push([start, k.frame - 1]);
      start = null;
    }
  }
  if (start !== null) parts.push([start, frames - 1]);
  return parts;
}

const put = (keyframes: Keyframe[], key: Keyframe) =>
  [...keyframes.filter((k) => k.frame !== key.frame), key].sort((a, b) => a.frame - b.frame);

const gone = (frame: number): Keyframe => ({ frame, box: null, source: 'manual' });

/** A track may not start with nothing, and saying "gone" twice means nothing. */
const tidy = (keyframes: Keyframe[]) =>
  keyframes.filter((k, i) => k.box || (i > 0 && keyframes[i - 1].box));

export interface TracksState {
  tracks: Track[];
  selected: number | null;
  past: Track[][];
  future: Track[][];
  version: number;
}

export type TracksAction =
  | { type: 'add'; class_id: string; frame: number; box: Box }
  | { type: 'box'; number: number; frame: number; box: Box }
  | { type: 'forget'; number: number; frame: number }
  | { type: 'end'; number: number; frame: number }
  | { type: 'split'; number: number; frame: number }
  | { type: 'join'; number: number; other: number }
  | { type: 'class'; number: number; class_id: string }
  | { type: 'remove'; number: number }
  | { type: 'found'; tracks: Omit<Track, 'number'>[] }
  | { type: 'select'; number: number | null }
  | { type: 'undo' }
  | { type: 'redo' };

export const startTracks = (tracks: Track[]): TracksState => ({
  tracks,
  selected: null,
  past: [],
  future: [],
  version: 0,
});

const nextNumber = (tracks: Track[]) => Math.max(0, ...tracks.map((t) => t.number)) + 1;

export function tracksEditor(state: TracksState, action: TracksAction): TracksState {
  const { tracks } = state;
  const change = (next: Track[], selected = state.selected): TracksState => ({
    tracks: next,
    selected: next.some((t) => t.number === selected) ? selected : null,
    past: [...state.past, tracks].slice(-HISTORY),
    future: [],
    version: state.version + 1,
  });
  /** Change one track. It goes away if nothing is left of it. */
  const edit = (number: number, how: (track: Track) => Track) =>
    change(
      tracks
        .map((t) => (t.number === number ? how(t) : t))
        .map((t) => ({ ...t, keyframes: tidy(t.keyframes) }))
        .filter((t) => t.keyframes.length),
      number,
    );
  switch (action.type) {
    case 'add': {
      const { class_id, frame, box } = action;
      const number = nextNumber(tracks);
      const keyframes: Keyframe[] = [{ frame, box, source: 'manual' }];
      return change([...tracks, { number, class_id, keyframes }], number);
    }
    case 'box':
      return edit(action.number, (t) => ({
        ...t,
        keyframes: put(t.keyframes, { frame: action.frame, box: action.box, source: 'manual' }),
      }));
    case 'forget':
      return edit(action.number, (t) => ({
        ...t,
        keyframes: t.keyframes.filter((k) => k.frame !== action.frame),
      }));
    case 'end':
      return edit(action.number, (t) => ({
        ...t,
        keyframes: [...before(t, action.frame), gone(action.frame)],
      }));
    case 'split': {
      const track = tracks.find((t) => t.number === action.number);
      const box = track && boxAt(track, action.frame);
      if (!box || track.keyframes[0].frame >= action.frame) return state;
      const number = nextNumber(tracks);
      const start: Keyframe = { frame: action.frame, box, source: 'manual' };
      const rest = track.keyframes.filter((k) => k.frame > action.frame);
      const first = { ...track, keyframes: [...before(track, action.frame), gone(action.frame)] };
      const second = { ...track, number, keyframes: [start, ...rest] };
      return change([...tracks.map((t) => (t === track ? first : t)), second], number);
    }
    case 'join': {
      const pair = [action.number, action.other].map((n) => tracks.find((t) => t.number === n));
      const [track, other] = pair;
      if (!track || !other || track === other) return state;
      // Where both have a box, the one that starts later knows better.
      const [early, late] =
        track.keyframes[0].frame <= other.keyframes[0].frame ? [track, other] : [other, track];
      const start = late.keyframes[0].frame;
      const keyframes = [...before(early, start), ...late.keyframes];
      return change(
        tracks.filter((t) => t !== other).map((t) => (t === track ? { ...t, keyframes } : t)),
        track.number,
      );
    }
    case 'class':
      return edit(action.number, (t) => ({ ...t, class_id: action.class_id }));
    case 'remove':
      return change(tracks.filter((t) => t.number !== action.number));
    case 'found': {
      const fresh = action.tracks.filter((f) => !tracks.some((t) => isSame(t, f)));
      if (!fresh.length) return state;
      const first = nextNumber(tracks);
      return change([...tracks, ...fresh.map((t, i) => ({ ...t, number: first + i }))]);
    }
    case 'select':
      return { ...state, selected: action.number };
    case 'undo': {
      const previous = state.past.at(-1);
      if (!previous) return state;
      const next = change(previous);
      return { ...next, past: state.past.slice(0, -1), future: [tracks, ...state.future] };
    }
    case 'redo': {
      const [following, ...future] = state.future;
      return following ? { ...change(following), future } : state;
    }
  }
}

/** The keyframes before a frame, such that no box before it moves. */
function before(track: Track, frame: number): Keyframe[] {
  const keyframes = track.keyframes.filter((k) => k.frame < frame);
  const last = keyframes.at(-1);
  const box = boxAt(track, frame - 1);
  // The path was heading for a keyframe that is now cut off, so say how far it got.
  if (box && last?.box && last.box !== box) {
    keyframes.push({ frame: frame - 1, box, source: last.source });
  }
  return keyframes;
}

function overlap(a: Box, b: Box): number {
  const w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
  const h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
  if (w <= 0 || h <= 0) return 0;
  return (w * h) / (a.w * a.h + b.w * b.h - w * h);
}

/** Whether a found track follows an object that is already there. */
function isSame(track: Track, found: Omit<Track, 'number'>): boolean {
  const boxes = found.keyframes.flatMap((k) => {
    const here = k.box && boxAt(track, k.frame);
    return here && k.box ? [overlap(here, k.box)] : [];
  });
  return boxes.filter((v) => v > 0.5).length * 2 > found.keyframes.filter((k) => k.box).length;
}
