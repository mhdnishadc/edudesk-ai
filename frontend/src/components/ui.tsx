import type { ButtonHTMLAttributes, ReactNode } from "react";

import { ApiError } from "../api/client";
import type { TicketStatus } from "../api/types";
import { humanize } from "../lib/format";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

type Tone = "neutral" | "accent" | "good" | "warning" | "critical" | "info";

const TONES: Record<Tone, string> = {
  neutral: "bg-gray-100 text-gray-700 ring-gray-200",
  accent: "bg-blue-50 text-blue-800 ring-blue-200",
  info: "bg-sky-50 text-sky-800 ring-sky-200",
  good: "bg-green-50 text-green-800 ring-green-200",
  warning: "bg-amber-50 text-amber-900 ring-amber-300",
  critical: "bg-red-50 text-red-800 ring-red-200",
};

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span
      className={cx(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset",
        TONES[tone],
      )}
    >
      {children}
    </span>
  );
}

// Status is never color alone: every badge carries an icon glyph and its label.
const STATUS: Record<TicketStatus, { tone: Tone; icon: string }> = {
  received: { tone: "neutral", icon: "○" },
  processing: { tone: "info", icon: "◔" },
  awaiting_approval: { tone: "warning", icon: "⏸" },
  needs_review: { tone: "warning", icon: "!" },
  resolved: { tone: "good", icon: "✓" },
  escalated: { tone: "critical", icon: "▲" },
  failed: { tone: "critical", icon: "✕" },
};

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS[status as TicketStatus] ?? { tone: "neutral" as Tone, icon: "•" };
  return (
    <Badge tone={s.tone}>
      <span aria-hidden>{s.icon}</span>
      {humanize(status)}
    </Badge>
  );
}

const TOOL_STATUS: Record<string, Tone> = {
  pending_approval: "warning",
  approved: "info",
  executed: "good",
  rejected: "neutral",
  failed: "critical",
  succeeded: "good",
  running: "info",
  interrupted: "warning",
};

export function StateBadge({ status }: { status: string }) {
  return <Badge tone={TOOL_STATUS[status] ?? "neutral"}>{humanize(status)}</Badge>;
}

export function UrgencyBadge({ urgency }: { urgency: string | null }) {
  if (!urgency) return <span className="text-gray-400">–</span>;
  const tone: Tone =
    urgency === "critical" ? "critical" : urgency === "high" ? "warning" : "neutral";
  return <Badge tone={tone}>{urgency}</Badge>;
}

export function Card({
  title,
  actions,
  children,
  className,
  padded = true,
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  padded?: boolean;
}) {
  return (
    <section className={cx("rounded-lg border border-gray-200 bg-white shadow-xs", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-gray-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-gray-900">{title}</h2>
          {actions}
        </header>
      )}
      <div className={padded ? "p-4" : undefined}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold text-gray-900">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-gray-600">{subtitle}</p>}
      </div>
      {actions && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

type Variant = "primary" | "secondary" | "danger" | "ghost";
const VARIANTS: Record<Variant, string> = {
  primary: "bg-blue-700 text-white hover:bg-blue-800 disabled:bg-blue-300",
  secondary: "bg-white text-gray-800 ring-1 ring-inset ring-gray-300 hover:bg-gray-50",
  danger: "bg-white text-red-700 ring-1 ring-inset ring-red-300 hover:bg-red-50",
  ghost: "text-gray-700 hover:bg-gray-100",
};

export function Button({
  variant = "primary",
  className,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant }) {
  return (
    <button
      type="button"
      {...props}
      className={cx(
        "inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
        VARIANTS[variant],
        className,
      )}
    />
  );
}

export const inputClass =
  "block w-full rounded-md border-0 bg-white px-3 py-1.5 text-sm text-gray-900 ring-1 ring-inset ring-gray-300 placeholder:text-gray-400 focus:ring-2 focus:ring-inset focus:ring-blue-600";

export function Field({
  label,
  hint,
  children,
  htmlFor,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
  htmlFor?: string;
}) {
  return (
    <div>
      <label htmlFor={htmlFor} className="mb-1 block text-sm font-medium text-gray-800">
        {label}
      </label>
      {children}
      {hint && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
    </div>
  );
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 py-6 text-sm text-gray-500">
      <span className="h-4 w-4 animate-spin rounded-full border-2 border-gray-300 border-t-blue-700" />
      {label}…
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="rounded-md border border-dashed border-gray-300 px-6 py-10 text-center">
      <p className="text-sm font-medium text-gray-800">{title}</p>
      {children && <div className="mt-1 text-sm text-gray-500">{children}</div>}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const message =
    error instanceof ApiError ? error.message : error instanceof Error ? error.message : "Error";
  return (
    <div role="alert" className="rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
      <span className="font-medium">Something went wrong:</span> {message}
      {onRetry && (
        <button type="button" onClick={onRetry} className="ml-2 font-medium underline">
          Retry
        </button>
      )}
    </div>
  );
}

export function JsonView({ value, label = "JSON" }: { value: unknown; label?: string }) {
  if (value === null || value === undefined) return <span className="text-gray-400">–</span>;
  return (
    <details className="group">
      <summary className="cursor-pointer text-xs font-medium text-blue-700 hover:underline">
        {label}
      </summary>
      <pre className="mt-2 max-h-80 overflow-auto rounded bg-gray-50 p-2 text-xs leading-5 text-gray-800 ring-1 ring-gray-200">
        {JSON.stringify(value, null, 2)}
      </pre>
    </details>
  );
}

export function Table({ children }: { children: ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-200 text-sm">{children}</table>
    </div>
  );
}

export function Th({ children, align = "left" }: { children?: ReactNode; align?: "left" | "right" }) {
  return (
    <th
      scope="col"
      className={cx(
        "whitespace-nowrap px-3 py-2 text-xs font-semibold uppercase tracking-wide text-gray-500",
        align === "right" ? "text-right" : "text-left",
      )}
    >
      {children}
    </th>
  );
}

export function Td({
  children,
  align = "left",
  className,
}: {
  children?: ReactNode;
  align?: "left" | "right";
  className?: string;
}) {
  return (
    <td
      className={cx(
        "px-3 py-2 align-top text-gray-800",
        align === "right" && "text-right tabular-nums",
        className,
      )}
    >
      {children}
    </td>
  );
}
