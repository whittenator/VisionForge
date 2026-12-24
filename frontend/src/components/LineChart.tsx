import { useId, useState, type PointerEvent } from 'react';

interface Datum {
  x: number;
  y: number;
}

const WIDTH = 560;
const HEIGHT = 200;
const PAD = { left: 48, right: 16, top: 12, bottom: 28 };

/** Round numbers that cover the range, for the grid. */
export function ticks(low: number, high: number, count = 4): number[] {
  if (high <= low) return [low];
  const raw = (high - low) / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * power).find((s) => s >= raw) ?? raw;
  const out = [];
  for (let v = Math.floor(low / step) * step; v < high + step * 0.999; v += step) {
    out.push(Number(v.toPrecision(12)));
  }
  return out;
}

/** One measure over training passes. The title names it, so there is no legend. */
export function LineChart({
  title,
  data,
  format,
}: {
  title: string;
  data: Datum[];
  format: (value: number) => string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const titleId = useId();
  if (data.length === 0) return null;
  const xs = data.map((d) => d.x);
  const ys = data.map((d) => d.y);
  const grid = ticks(Math.min(0, ...ys), Math.max(...ys) || 1);
  const [yLow, yHigh] = [grid[0], grid.at(-1)!];
  const [xLow, xHigh] = [Math.min(...xs), Math.max(...xs)];
  const px = (x: number) =>
    PAD.left + ((x - xLow) / (xHigh - xLow || 1)) * (WIDTH - PAD.left - PAD.right);
  const py = (y: number) =>
    HEIGHT - PAD.bottom - ((y - yLow) / (yHigh - yLow || 1)) * (HEIGHT - PAD.top - PAD.bottom);
  const move = (e: PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const at = ((e.clientX - box.left) / box.width) * WIDTH;
    let best = 0;
    data.forEach((d, i) => {
      if (Math.abs(px(d.x) - at) < Math.abs(px(data[best].x) - at)) best = i;
    });
    setActive(best);
  };
  const shown = data[active ?? data.length - 1];
  return (
    <figure className="card">
      <figcaption className="mb-2 flex items-baseline justify-between gap-4 text-sm">
        <span id={titleId} className="font-medium">
          {title}
        </span>
        <span className="text-soft">
          Pass {shown.x}: <span className="text-ink tabular-nums">{format(shown.y)}</span>
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-labelledby={titleId}
        className="w-full touch-none"
        onPointerMove={move}
        onPointerLeave={() => setActive(null)}
      >
        {grid.map((y) => (
          <g key={y}>
            <line x1={PAD.left} x2={WIDTH - PAD.right} y1={py(y)} y2={py(y)} stroke="#36414c" />
            <text x={PAD.left - 8} y={py(y) + 4} textAnchor="end" fontSize="12" fill="#b3bec8">
              {format(y)}
            </text>
          </g>
        ))}
        {[...new Set([xLow, xHigh])].map((x) => (
          <text key={x} x={px(x)} y={HEIGHT - 8} textAnchor="middle" fontSize="12" fill="#b3bec8">
            {x}
          </text>
        ))}
        <polyline
          points={data.map((d) => `${px(d.x)},${py(d.y)}`).join(' ')}
          fill="none"
          stroke="#3987e5"
          strokeWidth="2"
          strokeLinejoin="round"
        />
        {active !== null && (
          <line
            x1={px(shown.x)}
            x2={px(shown.x)}
            y1={PAD.top}
            y2={HEIGHT - PAD.bottom}
            stroke="#7b8794"
          />
        )}
        <circle
          cx={px(shown.x)}
          cy={py(shown.y)}
          r="5"
          fill="#3987e5"
          stroke="#181e24"
          strokeWidth="2"
        />
      </svg>
      <details className="mt-2 text-sm">
        <summary className="text-soft">Show as a table</summary>
        <div className="mt-2 max-h-48 overflow-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Pass</th>
                <th>{title}</th>
              </tr>
            </thead>
            <tbody>
              {data.map((d) => (
                <tr key={d.x}>
                  <td>{d.x}</td>
                  <td className="tabular-nums">{format(d.y)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
