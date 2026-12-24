import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type PointerEvent,
  type Ref,
} from 'react';
import {
  area,
  boxFrom,
  fit,
  handles,
  isWorthKeeping,
  moveHandle,
  moveShape,
  toImage,
  zoomAt,
  type Vec,
  type View,
} from '../lib/editor';
import type { Item, Label, LabelClass, Shape } from '../lib/types';

export type Tool = 'select' | 'box' | 'polygon' | 'point';

export interface CanvasHandle {
  zoom: (factor: number) => void;
  fit: () => void;
  /** Finish or take back an outline that is being drawn. Returns false if there is none. */
  draft: (action: 'finish' | 'back' | 'cancel') => boolean;
}

type Drag =
  | { kind: 'pan'; from: Vec; view: View }
  | { kind: 'box'; from: Vec; to: Vec }
  | { kind: 'move'; index: number; from: Vec; shape: Shape }
  | { kind: 'handle'; index: number; handle: number; shape: Shape };

interface Props {
  ref: Ref<CanvasHandle>;
  src: string;
  alt: string;
  size: Vec;
  labels: Label[];
  selected: number | null;
  suggestions: Item[];
  classes: Map<string, LabelClass>;
  tool: Tool;
  panning: boolean;
  readOnly: boolean;
  activeColor: string;
  onAdd: (shape: Shape) => void;
  onSelect: (index: number | null) => void;
  onReplace: (index: number, shape: Shape) => void;
  onAccept: (index: number) => void;
}

const withShape = (label: Label, shape: Shape) => ({ ...label, ...shape }) as Label;

export function Canvas({ ref, ...props }: Props) {
  const { size, labels, selected, classes, tool, readOnly, onAdd } = props;
  const frame = useRef<SVGSVGElement>(null);
  const [view, setView] = useState<View>({ scale: 1, x: 0, y: 0 });
  const [drag, setDrag] = useState<Drag | null>(null);
  const [draft, setDraft] = useState<Vec[]>([]);
  const [cursor, setCursor] = useState<Vec | null>(null);
  const [width, height] = size;

  const showAll = useCallback(() => {
    const box = frame.current?.getBoundingClientRect();
    if (box?.width) setView(fit([width, height], [box.width, box.height]));
  }, [width, height]);

  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    const observer = new ResizeObserver(showAll);
    observer.observe(element);
    return () => observer.disconnect();
  }, [showAll]);

  // React attaches wheel listeners as passive, which cannot stop the page from scrolling.
  useEffect(() => {
    const element = frame.current;
    if (!element) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      const box = element.getBoundingClientRect();
      const at: Vec = [e.clientX - box.left, e.clientY - box.top];
      setView((v) => zoomAt(v, at, Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015))));
    };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, []);

  const finish = (points: Vec[]) => {
    const rounded = points.map(([x, y]): Vec => [
      Math.round(Math.min(Math.max(x, 0), width) * 100) / 100,
      Math.round(Math.min(Math.max(y, 0), height) * 100) / 100,
    ]);
    const shape: Shape = { type: 'polygon', geometry: { points: rounded } };
    setDraft([]);
    if (isWorthKeeping(shape)) onAdd(shape);
  };

  useImperativeHandle(ref, () => ({
    zoom: (factor) => {
      const box = frame.current!.getBoundingClientRect();
      setView((v) => zoomAt(v, [box.width / 2, box.height / 2], factor));
    },
    fit: showAll,
    draft: (action) => {
      if (!draft.length) return false;
      if (action === 'finish') finish(draft);
      else setDraft(action === 'back' ? draft.slice(0, -1) : []);
      return true;
    },
  }));

  const onScreen = (e: PointerEvent): Vec => {
    const box = frame.current!.getBoundingClientRect();
    return [e.clientX - box.left, e.clientY - box.top];
  };

  const down = (e: PointerEvent<SVGSVGElement>) => {
    if (e.button === 2) return;
    const screen = onScreen(e);
    const at = toImage(view, screen);
    const data = (e.target as SVGElement).dataset;
    e.currentTarget.setPointerCapture(e.pointerId);
    if (e.button === 1 || props.panning) {
      e.preventDefault();
      setDrag({ kind: 'pan', from: screen, view });
    } else if (draft.length) {
      const [fx, fy] = draft[0];
      const near = Math.hypot(at[0] - fx, at[1] - fy) * view.scale < 10;
      if (near && draft.length >= 3) finish(draft);
      else setDraft([...draft, at]);
    } else if (!readOnly && data.handle !== undefined && selected !== null) {
      const shape = labels[selected];
      setDrag({ kind: 'handle', index: selected, handle: Number(data.handle), shape });
    } else if (!readOnly && data.suggestion !== undefined) {
      props.onAccept(Number(data.suggestion));
    } else if (tool === 'select' || readOnly) {
      if (data.label === undefined) {
        props.onSelect(null);
        setDrag({ kind: 'pan', from: screen, view });
      } else {
        const index = Number(data.label);
        props.onSelect(index);
        if (!readOnly) setDrag({ kind: 'move', index, from: at, shape: labels[index] });
      }
    } else if (tool === 'box') {
      props.onSelect(null);
      setDrag({ kind: 'box', from: at, to: at });
    } else if (tool === 'polygon') {
      props.onSelect(null);
      setDraft([at]);
    } else if (at[0] >= 0 && at[1] >= 0 && at[0] <= width && at[1] <= height) {
      const geometry = { x: Math.round(at[0] * 100) / 100, y: Math.round(at[1] * 100) / 100 };
      onAdd({ type: 'point', geometry });
    }
  };

  const move = (e: PointerEvent<SVGSVGElement>) => {
    const screen = onScreen(e);
    const at = toImage(view, screen);
    setCursor(at);
    if (!drag) return;
    if (drag.kind === 'pan') {
      setView({
        ...drag.view,
        x: drag.view.x + screen[0] - drag.from[0],
        y: drag.view.y + screen[1] - drag.from[1],
      });
    } else if (drag.kind === 'box') setDrag({ ...drag, to: at });
    else if (drag.kind === 'move') {
      const by: Vec = [at[0] - drag.from[0], at[1] - drag.from[1]];
      setDrag({ ...drag, shape: moveShape(labels[drag.index], by, width, height) });
    } else {
      const shape = moveHandle(labels[drag.index], drag.handle, at, width, height);
      setDrag({ ...drag, shape });
    }
  };

  const up = () => {
    if (drag?.kind === 'box') {
      const shape = boxFrom(drag.from, drag.to, width, height);
      if (isWorthKeeping(shape)) onAdd(shape);
    } else if ((drag?.kind === 'move' || drag?.kind === 'handle') && isWorthKeeping(drag.shape)) {
      const before = labels[drag.index].geometry;
      if (JSON.stringify(before) !== JSON.stringify(drag.shape.geometry)) {
        props.onReplace(drag.index, drag.shape);
      }
    }
    setDrag(null);
  };

  const edited = drag?.kind === 'move' || drag?.kind === 'handle' ? drag : null;
  const shown = labels.map((l, i) => (edited?.index === i ? withShape(l, edited.shape) : l));
  // Small shapes go on top, or a large one would cover them and they could not be clicked.
  const order = shown.map((_, i) => i).sort((a, b) => area(shown[b]) - area(shown[a]));
  const px = 1 / view.scale;
  const cursorStyle = props.panning
    ? drag
      ? 'grabbing'
      : 'grab'
    : tool === 'select' || readOnly
      ? 'default'
      : 'crosshair';

  return (
    <svg
      ref={frame}
      role="img"
      aria-label={props.alt}
      className="h-full w-full touch-none bg-black/40 select-none"
      style={{ cursor: cursorStyle }}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={() => setDrag(null)}
      onPointerLeave={() => setCursor(null)}
      onDoubleClick={() => draft.length >= 3 && finish(draft.slice(0, -1))}
      data-testid="canvas"
      data-view={`${view.scale},${view.x},${view.y}`}
    >
      <g transform={`translate(${view.x} ${view.y}) scale(${view.scale})`}>
        <image
          href={props.src}
          width={width}
          height={height}
          style={{ imageRendering: view.scale > 3 ? 'pixelated' : 'auto' }}
        />
        {props.suggestions.map((s, i) => (
          <ShapeView
            key={`s${i}`}
            shape={s}
            color={classes.get(s.class_id)?.color ?? '#fff'}
            px={px}
            dashed
            data={{ 'data-suggestion': i }}
            title={`Suggestion: ${classes.get(s.class_id)?.name}, ${Math.round(s.score * 100)}% sure. Click to accept.`}
            clickable={!readOnly}
          />
        ))}
        {order.map((i) => (
          <ShapeView
            key={i}
            shape={shown[i]}
            color={classes.get(shown[i].class_id)?.color ?? '#fff'}
            px={px}
            active={i === selected}
            data={{ 'data-label': i }}
            title={classes.get(shown[i].class_id)?.name ?? ''}
            clickable={tool === 'select'}
          />
        ))}
        {!readOnly &&
          selected !== null &&
          shown[selected] &&
          handles(shown[selected]).map(([x, y], i) => (
            <circle
              key={i}
              data-handle={i}
              cx={x}
              cy={y}
              r={6 * px}
              fill="#fff"
              stroke="#101418"
              strokeWidth={1.5 * px}
              style={{ cursor: 'move' }}
            />
          ))}
        {drag?.kind === 'box' && (
          <ShapeView
            shape={boxFrom(drag.from, drag.to, width, height)}
            color={props.activeColor}
            px={px}
            active
          />
        )}
        {draft.length > 0 && (
          <g pointerEvents="none">
            <polyline
              points={[...draft, ...(cursor ? [cursor] : [])].join(' ')}
              fill={props.activeColor}
              fillOpacity={0.15}
              stroke={props.activeColor}
              strokeWidth={2 * px}
            />
            {draft.map(([x, y], i) => (
              <circle
                key={i}
                cx={x}
                cy={y}
                r={(i === 0 ? 6 : 3.5) * px}
                fill={i === 0 ? '#fff' : props.activeColor}
              />
            ))}
          </g>
        )}
      </g>
    </svg>
  );
}

function ShapeView({
  shape,
  color,
  px,
  active = false,
  dashed = false,
  clickable = false,
  data,
  title,
}: {
  shape: Shape;
  color: string;
  /** The size of one screen pixel in image units. */
  px: number;
  active?: boolean;
  dashed?: boolean;
  clickable?: boolean;
  data?: Record<string, number>;
  title?: string;
}) {
  const style = {
    fill: color,
    fillOpacity: active ? 0.28 : dashed ? 0.05 : 0.14,
    stroke: color,
    strokeWidth: (active ? 3 : 2) * px,
    strokeDasharray: dashed ? `${7 * px} ${5 * px}` : undefined,
    pointerEvents: clickable ? ('all' as const) : ('none' as const),
    ...data,
  };
  const label = title ? <title>{title}</title> : null;
  switch (shape.type) {
    case 'box': {
      const { x, y, w, h } = shape.geometry;
      return (
        <rect x={x} y={y} width={w} height={h} {...style}>
          {label}
        </rect>
      );
    }
    case 'polygon':
      return (
        <polygon points={shape.geometry.points.join(' ')} {...style}>
          {label}
        </polygon>
      );
    case 'point':
      return (
        <circle
          {...style}
          cx={shape.geometry.x}
          cy={shape.geometry.y}
          r={7 * px}
          fillOpacity={0.9}
          stroke={active ? '#fff' : '#101418'}
        >
          {label}
        </circle>
      );
    default:
      return null;
  }
}
