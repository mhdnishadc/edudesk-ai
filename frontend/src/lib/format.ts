const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
const dayFmt = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });
const rel = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
const int = new Intl.NumberFormat();

export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));
export const formatDay = (iso: string) => dayFmt.format(new Date(`${iso.slice(0, 10)}T00:00:00`));
export const formatInt = (n: number) => int.format(n);

export function formatRelative(iso: string): string {
  const secs = (new Date(iso).getTime() - Date.now()) / 1000;
  const abs = Math.abs(secs);
  if (abs < 60) return rel.format(Math.round(secs), "second");
  if (abs < 3600) return rel.format(Math.round(secs / 60), "minute");
  if (abs < 86400) return rel.format(Math.round(secs / 3600), "hour");
  return rel.format(Math.round(secs / 86400), "day");
}

/** USD; small amounts (LLM costs) keep 4 decimals so they don't round to $0.00. */
export function formatUsd(n: number): string {
  const digits = n !== 0 && Math.abs(n) < 1 ? 4 : 2;
  return new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(n);
}

export const formatPct = (n: number, digits = 0) =>
  new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: digits }).format(n);

export const formatMs = (ms: number | null) =>
  ms === null ? "–" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;

export const humanize = (s: string) => s.replace(/_/g, " ");
