import { describe, expect, it } from 'vitest';
import {
  boxFrom,
  editor,
  emptyEditor,
  fit,
  isWorthKeeping,
  moveHandle,
  moveShape,
  toImage,
  zoomAt,
} from './editor';
import type { Label, Shape } from './types';

const label = (x: number): Label => ({
  type: 'box',
  geometry: { x, y: 0, w: 10, h: 10 },
  class_id: 'a',
  source: 'manual',
});

describe('editor', () => {
  it('undoes and redoes every kind of change', () => {
    let s = editor(emptyEditor, { type: 'add', labels: [label(1)] });
    expect(s.selected).toBe(0);
    s = editor(s, { type: 'add', labels: [label(2)] });
    s = editor(s, { type: 'replace', index: 0, label: label(9) });
    s = editor(s, { type: 'remove', index: 1 });
    const final = s.labels;
    for (let i = 0; i < 4; i += 1) s = editor(s, { type: 'undo' });
    expect(s.labels).toEqual([]);
    for (let i = 0; i < 4; i += 1) s = editor(s, { type: 'redo' });
    expect(s.labels).toEqual(final);
    expect(s.labels).toEqual([label(9)]);
  });

  it('forgets what was undone once something new is drawn', () => {
    let s = editor(emptyEditor, { type: 'add', labels: [label(1)] });
    s = editor(s, { type: 'undo' });
    s = editor(s, { type: 'add', labels: [label(2)] });
    expect(editor(s, { type: 'redo' })).toBe(s);
  });

  it('counts an undo as a change that needs saving, but not a selection', () => {
    const one = editor(emptyEditor, { type: 'add', labels: [label(1)] });
    expect(editor(one, { type: 'undo' }).version).toBe(2);
    expect(editor(one, { type: 'select', index: null }).version).toBe(1);
  });
});

describe('shapes', () => {
  it('draws boxes in any direction and keeps them inside the image', () => {
    const expected = { type: 'box', geometry: { x: 0, y: 5, w: 20, h: 25 } };
    expect(boxFrom([20, 30], [-5, 5], 100, 100)).toEqual(expected);
  });

  it('can drag a corner past the opposite one', () => {
    const box = boxFrom([10, 10], [20, 20], 100, 100);
    expect(moveHandle(box, 0, [30, 40], 100, 100).geometry).toEqual({ x: 20, y: 20, w: 10, h: 20 });
  });

  it('keeps the size of a shape that is pushed against the edge', () => {
    const box = boxFrom([10, 10], [20, 20], 100, 100);
    expect(moveShape(box, [500, -500], 100, 100).geometry).toEqual({ x: 90, y: 0, w: 10, h: 10 });
    const triangle: Shape = {
      type: 'polygon',
      geometry: { points: [[0, 0], [10, 0], [0, 10]] }, // prettier-ignore
    };
    const moved = moveShape(triangle, [95, 5], 100, 100);
    expect(moved.geometry).toEqual({ points: [[90, 5], [100, 5], [90, 15]] }); // prettier-ignore
  });

  it('ignores accidental clicks', () => {
    expect(isWorthKeeping(boxFrom([5, 5], [6, 40], 100, 100))).toBe(false);
    const flat: Shape = { type: 'polygon', geometry: { points: [[0, 0], [5, 5], [9, 9]] } }; // prettier-ignore
    expect(isWorthKeeping(flat)).toBe(false);
  });
});

describe('view', () => {
  it('keeps the point under the pointer in place while zooming', () => {
    const view = fit([400, 200], [800, 600]);
    const before = toImage(view, [123, 456]);
    const after = toImage(zoomAt(view, [123, 456], 3), [123, 456]);
    expect(after[0]).toBeCloseTo(before[0]);
    expect(after[1]).toBeCloseTo(before[1]);
  });
});
