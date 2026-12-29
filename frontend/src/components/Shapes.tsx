import type { Shape } from '../lib/types';

export interface DrawnShape {
  shape: Shape;
  color: string;
  dashed?: boolean;
  title: string;
}

function Mark({ shape, color, dashed, title }: DrawnShape) {
  const props = {
    fill: color,
    fillOpacity: 0.12,
    stroke: color,
    strokeWidth: 2.5,
    strokeDasharray: dashed ? '7 5' : undefined,
    vectorEffect: 'non-scaling-stroke' as const,
  };
  const label = <title>{title}</title>;
  switch (shape.type) {
    case 'box': {
      const { x, y, w, h } = shape.geometry;
      return (
        <rect x={x} y={y} width={w} height={h} {...props}>
          {label}
        </rect>
      );
    }
    case 'polygon':
      return (
        <polygon points={shape.geometry.points.join(' ')} {...props}>
          {label}
        </polygon>
      );
    default:
      return null;
  }
}

/** An image with shapes drawn on top, scaled to the available width. */
export function ShapesOnImage({
  src,
  alt,
  width,
  height,
  shapes,
}: {
  src: string;
  alt: string;
  width: number;
  height: number;
  shapes: DrawnShape[];
}) {
  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={alt}
      className="block h-auto max-h-[70vh] w-full rounded bg-page"
    >
      <image href={src} width={width} height={height} />
      {shapes.map((s, i) => (
        <Mark key={i} {...s} />
      ))}
    </svg>
  );
}
