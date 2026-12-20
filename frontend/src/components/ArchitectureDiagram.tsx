// The system flow as styled boxes (scales with the page, readable as text by screen
// readers). Mirrors the architecture in the README.

import type { ReactNode } from "react";

import { cx } from "./ui";

function Box({ title, sub, tone = "plain" }: { title: string; sub: string; tone?: "plain" | "agent" | "gate" }) {
  return (
    <div
      className={cx(
        "rounded-lg border px-4 py-3 text-center",
        tone === "plain" && "border-gray-300 bg-gray-50",
        tone === "agent" && "border-emerald-700/40 bg-emerald-50",
        tone === "gate" && "border-orange-700/40 bg-orange-50",
      )}
    >
      <p
        className={cx(
          "text-sm font-semibold",
          tone === "plain" && "text-gray-900",
          tone === "agent" && "text-emerald-900",
          tone === "gate" && "text-orange-900",
        )}
      >
        {title}
      </p>
      <p className="mt-0.5 text-xs text-gray-600">{sub}</p>
    </div>
  );
}

function Arrow({ down = false }: { down?: boolean }) {
  return (
    <div aria-hidden className={cx("grid place-items-center text-gray-400", down ? "py-1" : "px-1")}>
      {down ? "↓" : "→"}
    </div>
  );
}

function Row({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-stretch">{children}</div>;
}

export function ArchitectureDiagram() {
  return (
    <figure aria-label="EduDesk architecture">
      <Row>
        <Box title="Ticket sources" sub="Email, chat, webhook" />
        <Arrow />
        <Box title="FastAPI gateway" sub="API keys, HMAC-signed webhooks" />
        <Arrow />
        <Box title="Job queue" sub="Postgres SKIP LOCKED + workers" />
      </Row>
      <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr]">
        <div className="col-start-5"><Arrow down /></div>
      </div>
      <div className="rounded-xl border border-indigo-300 bg-indigo-50/60 p-4">
        <p className="mb-3 text-sm font-semibold text-indigo-900">
          LangGraph workflow <span className="font-normal text-indigo-800">· checkpointed in Postgres per ticket</span>
        </p>
        <Row>
          <Box tone="agent" title="Router agent" sub="Classify intent, urgency, language" />
          <Arrow />
          <Box tone="agent" title="Specialist agents" sub="Billing, technical, general" />
          <Arrow />
          <Box tone="gate" title="Approval gate" sub="Refunds and fee changes wait for a human" />
        </Row>
      </div>
      <div className="grid grid-cols-3">
        <Arrow down />
        <Arrow down />
        <Arrow down />
      </div>
      <div className="grid grid-cols-3 gap-6">
        <Box title="Postgres + pgvector" sub="Tickets, knowledge base, workflow state" />
        <Box title="Langfuse + evals" sub="Traces, cost, quality gates" />
        <Box title="Tools layer" sub="School records, email, Slack, MCP" />
      </div>
      <figcaption className="mt-4 text-xs text-gray-500">
        Every tool call is audited. Read-only lookups run immediately; anything that moves money is
        proposed, approved by a named operator, then executed exactly once.
      </figcaption>
    </figure>
  );
}
