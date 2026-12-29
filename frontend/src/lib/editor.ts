/** The labeling editor without its looks: what is drawn, selected, undone and saved. */
import type { Label, Polygon, Shape } from './types';

export type Vec = [number, number];

export interface EditorState {
  labels: Label[];
  selected: number | null;
  past: Label[][];
  future: Label[][];
  /** Goes up with every change, so that saving knows whether anything is new. */
  version: number;
}

export type EditorAction =
  | { type: 'load'; labels: Label[] }
  | { type: 'add'; labels: Label[] }
  | { type: 'replace'; index: number; label: Label }
  | { type: 'remove'; index: number }
  | { type: 'set'; labels: Label[] }
  | { type: 'select'; index: number | null }
  | { type: 'undo' }
  | { type: 'redo' };

const HISTORY = 100;

export const emptyEditor: EditorState = {
  labels: [],
  selected: null,
  past: [],
  future: [],
  version: 0,
};

function change(state: EditorState, labels: Label[], selected: number | null): EditorState {
  return {
    labels,
    selected,
    past: [...state.past, state.labels].slice(-HISTORY),
    future: [],
    version: state.version + 1,
  };
}

export function editor(state: EditorState, action: EditorAction): EditorState {
  switch (action.type) {
    case 'load':
      return { ...emptyEditor, labels: action.labels };
    case 'add': {
      if (!action.labels.length) return state;
      const labels = [...state.labels, ...action.labels];
      return change(state, labels, action.labels.length === 1 ? labels.length - 1 : null);
    }
    case 'replace':
      return change(
        state,
        state.labels.map((l, i) => (i === action.index ? action.label : l)),
        action.index,
      );
    case 'remove':
      return change(
        state,
        state.labels.filter((_, i) => i !== action.index),
        null,
      );
    case 'set':
      return change(state, action.labels, null);
    case 'select':
      return { ...state, selected: action.index };
    case 'undo': {
      const previous = state.past.at(-1);
      if (!previous) return state;
      return {
        labels: previous,
        selected: null,
        past: state.past.slice(0, -1),
        future: [state.labels, ...state.future],
        version: state.version + 1,
      };
    }
    case 'redo': {
      const [next, ...future] = state.future;
      if (!next) return state;
      return {
        labels: next,
        selected: null,
        past: [...state.past, state.labels],
        future,
        version: state.version + 1,
      };
    }
  }
}

const clamp = (v: number, low: number, high: number) => Math.min(Math.max(v, low), high);
const round = (v: number) => Math.round(v * 100) / 100;

export function boxFrom(a: Vec, b: Vec, width: number, height: number): Shape {
  const [x0, x1] = [a[0], b[0]].map((v) => clamp(v, 0, width)).sort((m, n) => m - n);
  const [y0, y1] = [a[1], b[1]].map((v) => clamp(v, 0, height)).sort((m, n) => m - n);
  const geometry = { x: round(x0), y: round(y0), w: round(x1 - x0), h: round(y1 - y0) };
  return { type: 'box', geometry };
}

/** The points that can be dragged to change a shape. */
export function handles(shape: Shape): Vec[] {
  switch (shape.type) {
    case 'box': {
      const { x, y, w, h } = shape.geometry;
      return [
        [x, y],
        [x + w, y],
        [x + w, y + h],
        [x, y + h],
      ];
    }
    case 'polygon':
      return shape.geometry.points;
    default:
      return [];
  }
}

export function moveHandle(
  shape: Shape,
  index: number,
  to: Vec,
  width: number,
  height: number,
): Shape {
  if (shape.type === 'box') {
    const opposite = handles(shape)[(index + 2) % 4];
    return boxFrom(opposite, to, width, height);
  }
  if (shape.type === 'polygon') {
    const point: Vec = [round(clamp(to[0], 0, width)), round(clamp(to[1], 0, height))];
    const points = shape.geometry.points.map((p, i) => (i === index ? point : p));
    return { type: 'polygon', geometry: { points } };
  }
  return shape;
}

/** Move a whole shape, stopping at the edges of the image so it keeps its form. */
export function moveShape(shape: Shape, by: Vec, width: number, height: number): Shape {
  const points =
    shape.type === 'point' ? [[shape.geometry.x, shape.geometry.y] as Vec] : handles(shape);
  if (!points.length) return shape;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const dx = clamp(by[0], -Math.min(...xs), width - Math.max(...xs));
  const dy = clamp(by[1], -Math.min(...ys), height - Math.max(...ys));
  switch (shape.type) {
    case 'box': {
      const g = shape.geometry;
      return { type: 'box', geometry: { ...g, x: round(g.x + dx), y: round(g.y + dy) } };
    }
    case 'point': {
      const g = shape.geometry;
      return { type: 'point', geometry: { x: round(g.x + dx), y: round(g.y + dy) } };
    }
    case 'polygon': {
      const moved = shape.geometry.points.map(([x, y]): Vec => [round(x + dx), round(y + dy)]);
      return { type: 'polygon', geometry: { points: moved } };
    }
    default:
      return shape;
  }
}

export function area(shape: Shape): number {
  if (shape.type === 'box') return shape.geometry.w * shape.geometry.h;
  if (shape.type === 'polygon') return polygonArea(shape.geometry);
  return 0;
}

function polygonArea({ points }: Polygon): number {
  let sum = 0;
  points.forEach(([x, y], i) => {
    const [nx, ny] = points[(i + 1) % points.length];
    sum += x * ny - nx * y;
  });
  return Math.abs(sum) / 2;
}

/** Whether a shape is large enough to keep. Filters out accidental clicks. */
export function isWorthKeeping(shape: Shape): boolean {
  if (shape.type === 'box') return shape.geometry.w >= 2 && shape.geometry.h >= 2;
  if (shape.type === 'polygon') return shape.geometry.points.length >= 3 && area(shape) >= 4;
  return true;
}

export interface View {
  scale: number;
  x: number;
  y: number;
}

/** The view that shows the whole image, centered. */
export function fit(image: Vec, frame: Vec, margin = 24): View {
  const scale = Math.max(
    0.01,
    Math.min((frame[0] - margin * 2) / image[0], (frame[1] - margin * 2) / image[1]),
  );
  return {
    scale,
    x: (frame[0] - image[0] * scale) / 2,
    y: (frame[1] - image[1] * scale) / 2,
  };
}

/** Zoom while keeping the image point under the pointer in place. */
export function zoomAt(view: View, at: Vec, factor: number): View {
  const scale = clamp(view.scale * factor, 0.02, 60);
  const ratio = scale / view.scale;
  return { scale, x: at[0] - (at[0] - view.x) * ratio, y: at[1] - (at[1] - view.y) * ratio };
}

export const toImage = (view: View, at: Vec): Vec => [
  (at[0] - view.x) / view.scale,
  (at[1] - view.y) / view.scale,
];
