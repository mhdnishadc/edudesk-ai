// Charts follow the dataviz method: single-series magnitude uses one hue (the
// reference blue, validated), text stays in text inks, every mark has a hover
// tooltip, and each chart offers a table view so nothing is color- or hover-only.

import { useId, useState } from "react";

import { formatDay, formatInt, humanize } from "../lib/format";
import { cx } from "./ui";

const SERIES = "var(--series-1)";

export function StatTile({
  label,
  value,
  hint,
  emphasis,
}: {
  label: string;
  value: string;
  hint?: string;
  emphasis?: "warning";
}) {
  return (
    <div
      className={cx(
        "rounded-lg border bg-white px-4 py-3 shadow-xs",
        emphasis === "warning" ? "border-amber-300" : "border-gray-200",
      )}
    >
      <p className="text-xs font-medium uppercase tracking-wide text-gray-500">{label}</p>
      <p className="mt-1 text-3xl font-semibold tabular-nums text-gray-900">{value}</p>
      {hint && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
    </div>
  );
}

/** Horizontal bars for a categorical breakdown: labels and values are text, so the
 * bar is a reading aid, not the only carrier of the number. */
export function BarList({ data, empty = "No data yet" }: { data: Record<string, number>; empty?: string }) {
  const rows = Object.entries(data).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...rows.map(([, v]) => v));
  if (!rows.length) return <p className="py-4 text-sm text-gray-500">{empty}</p>;
  return (
    <ul className="space-y-2">
      {rows.map(([key, v]) => (
        <li key={key} className="grid grid-cols-[8rem_1fr_3rem] items-center gap-3 text-sm" title={`${humanize(key)}: ${v}`}>
          <span className="truncate text-gray-700">{humanize(key)}</span>
          <span className="h-2.5 rounded-full bg-gray-100">
            <span
              className="block h-2.5 rounded-full"
              style={{ width: `${(v / max) * 100}%`, background: SERIES, minWidth: v ? 4 : 0 }}
            />
          </span>
          <span className="text-right tabular-nums text-gray-900">{formatInt(v)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Daily ticket volume: one series, columns with 4px rounded tops anchored to the
 * baseline, a 2px gap between columns, hover tooltip, and a table toggle. */
export function VolumeChart({ data, days }: { data: { day: string; tickets: number }[]; days: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const [asTable, setAsTable] = useState(false);
  const titleId = useId();

  // Fill missing days so gaps read as zero, not as compressed time.
  const byDay = new Map(data.map((d) => [d.day, d.tickets]));
  const series: { day: string; tickets: number }[] = [];
  const today = new Date();
  for (let i = days - 1; i >= 0; i--) {
    const d = new Date(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate() - i));
    const key = d.toISOString().slice(0, 10);
    series.push({ day: key, tickets: byDay.get(key) ?? 0 });
  }

  const W = 640;
  const H = 180;
  const pad = { top: 12, right: 8, bottom: 24, left: 32 };
  const innerW = W - pad.left - pad.right;
  const innerH = H - pad.top - pad.bottom;
  const max = Math.max(1, ...series.map((s) => s.tickets));
  const niceMax = Math.max(2, Math.ceil(max / 2) * 2);
  const slot = innerW / series.length;
  const barW = Math.max(2, slot - 2);
  const y = (v: number) => pad.top + innerH - (v / niceMax) * innerH;
  const ticks = [0, niceMax / 2, niceMax];
  const hovered = hover !== null ? series[hover] : undefined;

  return (
    <div>
      <div className="mb-2 flex justify-end">
        <button
          type="button"
          onClick={() => setAsTable((t) => !t)}
          className="text-xs font-medium text-blue-700 hover:underline"
        >
          {asTable ? "Show chart" : "Show table"}
        </button>
      </div>
      {asTable ? (
        <div className="max-h-56 overflow-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs uppercase text-gray-500">
                <th className="py-1">Day</th>
                <th className="py-1 text-right">Tickets</th>
              </tr>
            </thead>
            <tbody>
              {series.map((s) => (
                <tr key={s.day} className="border-t border-gray-100">
                  <td className="py-1 text-gray-700">{formatDay(s.day)}</td>
                  <td className="py-1 text-right tabular-nums">{s.tickets}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="relative">
          <svg
            viewBox={`0 0 ${W} ${H}`}
            className="h-auto w-full"
            role="img"
            aria-labelledby={titleId}
            onMouseLeave={() => setHover(null)}
          >
            <title id={titleId}>Tickets per day, last {days} days</title>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={pad.left} x2={W - pad.right} y1={y(t)} y2={y(t)} stroke="var(--grid)" />
                <text x={pad.left - 6} y={y(t) + 4} textAnchor="end" fontSize="10" fill="var(--text-secondary)">
                  {t}
                </text>
              </g>
            ))}
            {series.map((s, i) => {
              const x = pad.left + i * slot + 1;
              const h = Math.max(0, pad.top + innerH - y(s.tickets));
              const r = Math.min(4, barW / 2, h);
              const top = pad.top + innerH - h;
              return (
                <g key={s.day}>
                  {h > 0 && (
                    <path
                      d={`M${x},${pad.top + innerH} V${top + r} Q${x},${top} ${x + r},${top} H${x + barW - r} Q${x + barW},${top} ${x + barW},${top + r} V${pad.top + innerH} Z`}
                      fill={SERIES}
                      opacity={hover === null || hover === i ? 1 : 0.45}
                    />
                  )}
                  {/* Hit target: the full column height, wider than the mark. */}
                  <rect
                    x={pad.left + i * slot}
                    y={pad.top}
                    width={slot}
                    height={innerH}
                    fill="transparent"
                    onMouseEnter={() => setHover(i)}
                  />
                  {(i === 0 || i === series.length - 1 || i % 7 === 0) && (
                    <text x={x + barW / 2} y={H - 6} textAnchor="middle" fontSize="10" fill="var(--text-secondary)">
                      {formatDay(s.day)}
                    </text>
                  )}
                </g>
              );
            })}
          </svg>
          {hovered && hover !== null && (
            <div
              className="pointer-events-none absolute -translate-x-1/2 rounded-md bg-gray-900 px-2 py-1 text-xs text-white shadow"
              style={{ left: `${((pad.left + hover * slot + slot / 2) / W) * 100}%`, top: 0 }}
            >
              {formatDay(hovered.day)}: <span className="font-semibold">{hovered.tickets}</span> tickets
            </div>
          )}
        </div>
      )}
    </div>
  );
}
