import { useState } from "react";
import { Link, useParams } from "react-router";

import { useReply, useReprocess, useTicket } from "../api/hooks";
import type { AgentRun, Message, TicketDetail, ToolCall } from "../api/types";
import { DecisionForm, PendingAction } from "../components/ApprovalActions";
import {
  Badge,
  Button,
  Card,
  cx,
  EmptyState,
  ErrorState,
  inputClass,
  JsonView,
  Spinner,
  StateBadge,
  StatusBadge,
  Table,
  Td,
  Th,
  UrgencyBadge,
} from "../components/ui";
import { formatDateTime, formatInt, formatMs, formatPct, formatUsd, humanize } from "../lib/format";

const REPROCESSABLE = new Set(["escalated", "needs_review", "failed"]);
const RUNNING = new Set(["received", "processing"]);

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-gray-500">{label}</dt>
      <dd className="mt-0.5 text-sm text-gray-900">{children}</dd>
    </div>
  );
}

function MessageBubble({ m }: { m: Message }) {
  const suggested = m.role === "system" && m.content.startsWith("Suggested reply");
  if (m.role === "system" && !suggested) {
    return (
      <li className="flex gap-2 rounded-md bg-gray-50 px-3 py-2 text-sm text-gray-700 ring-1 ring-gray-200">
        <span aria-hidden className="text-gray-400">ⓘ</span>
        <div className="min-w-0">
          <p className="whitespace-pre-wrap">{m.content}</p>
          <p className="mt-1 text-xs text-gray-400">{formatDateTime(m.created_at)}</p>
        </div>
      </li>
    );
  }
  const who =
    m.role === "customer"
      ? m.author ?? "Customer"
      : m.role === "agent"
        ? "EduDesk AI agent"
        : m.role === "human_agent"
          ? m.author ?? "Support agent"
          : "Suggested reply · not sent";
  const style =
    m.role === "customer"
      ? "bg-white ring-gray-200"
      : m.role === "agent"
        ? "bg-blue-50 ring-blue-200"
        : m.role === "human_agent"
          ? "bg-green-50 ring-green-200"
          : "border-2 border-dashed border-amber-300 bg-amber-50/50 ring-0";
  const content = suggested ? m.content.replace(/^Suggested reply \(not sent\):\s*/, "") : m.content;
  return (
    <li className={cx("rounded-lg px-4 py-3 ring-1", style)}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm font-semibold text-gray-900">
          {who}
          {suggested && <span className="ml-2 font-normal text-amber-900">— review and send it yourself</span>}
        </p>
        <p className="text-xs text-gray-500">{formatDateTime(m.created_at)}</p>
      </div>
      <p className="whitespace-pre-wrap text-sm leading-6 text-gray-800">{content}</p>
      {m.citations.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5" aria-label="Sources">
          {m.citations.map((c, i) => (
            <span
              key={`${c.source_uri}-${i}`}
              className="rounded border border-gray-300 bg-white px-1.5 py-0.5 font-mono text-xs text-gray-700"
              title={c.title ?? undefined}
            >
              {c.source_uri}
              {c.heading ? `#${c.heading}` : ""}
            </span>
          ))}
        </div>
      )}
    </li>
  );
}

function Conversation({ messages }: { messages: Message[] }) {
  if (!messages.length) return <EmptyState title="No messages" />;
  return <ol className="space-y-3">{messages.map((m) => <MessageBubble key={m.id} m={m} />)}</ol>;
}

function ReplyBox({ ticketId }: { ticketId: string }) {
  const reply = useReply();
  const [content, setContent] = useState("");
  const [resolve, setResolve] = useState(true);
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault();
        reply.mutate(
          { ticketId, content: content.trim(), resolve },
          { onSuccess: () => setContent("") },
        );
      }}
    >
      <label htmlFor="reply" className="block text-sm font-medium text-gray-800">
        Reply as a human agent
      </label>
      <textarea
        id="reply"
        rows={4}
        value={content}
        onChange={(e) => setContent(e.target.value)}
        className={inputClass}
        placeholder="Write the reply the customer will receive…"
      />
      <div className="flex items-center justify-between">
        <label className="flex items-center gap-2 text-sm text-gray-700">
          <input
            type="checkbox"
            checked={resolve}
            onChange={(e) => setResolve(e.target.checked)}
            className="h-4 w-4 rounded border-gray-300 text-blue-700"
          />
          Mark ticket as resolved
        </label>
        <Button type="submit" disabled={!content.trim() || reply.isPending}>
          {reply.isPending ? "Sending…" : "Send reply"}
        </Button>
      </div>
      {reply.error && <ErrorState error={reply.error} />}
    </form>
  );
}

function AgentTimeline({ runs }: { runs: AgentRun[] }) {
  if (!runs.length) return <p className="text-sm text-gray-500">No agent runs yet.</p>;
  return (
    <ol className="relative space-y-4 border-l border-gray-200 pl-5">
      {runs.map((r) => (
        <li key={r.id} className="relative">
          <span
            aria-hidden
            className={cx(
              "absolute -left-[26px] top-1 h-3 w-3 rounded-full ring-2 ring-white",
              r.status === "failed" ? "bg-red-600" : "bg-blue-600",
            )}
          />
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold text-gray-900">{r.agent_name}</span>
            <StateBadge status={r.status} />
            <span className="text-xs text-gray-500">
              {r.provider ?? "–"} · {r.model ?? "–"}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-gray-600 tabular-nums">
            {formatInt(r.input_tokens)} in / {formatInt(r.output_tokens)} out tokens · {formatMs(r.latency_ms)} ·{" "}
            {formatUsd(r.cost_usd)}
          </p>
          {r.error && <p className="mt-1 text-sm text-red-700">{r.error}</p>}
          <div className="mt-1">
            <JsonView value={r.output} label="Output" />
          </div>
        </li>
      ))}
    </ol>
  );
}

function ToolAudit({ calls }: { calls: ToolCall[] }) {
  if (!calls.length) return <p className="p-4 text-sm text-gray-500">The agents called no tools for this ticket.</p>;
  return (
    <Table>
      <thead className="bg-gray-50">
        <tr>
          <Th>Tool</Th>
          <Th>Arguments</Th>
          <Th>Status</Th>
          <Th>Approved by</Th>
          <Th>Result</Th>
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {calls.map((c) => (
          <tr key={c.id}>
            <Td>
              <span className="font-mono text-xs">{c.tool_name}</span>
              {c.side_effecting && (
                <div className="mt-1">
                  <Badge tone="warning">changes data</Badge>
                </div>
              )}
            </Td>
            <Td className="max-w-xs">
              <code className="break-all text-xs text-gray-700">{JSON.stringify(c.arguments)}</code>
            </Td>
            <Td><StateBadge status={c.status} /></Td>
            <Td className="text-xs text-gray-700">
              {c.approved_by ?? "–"}
              {c.approved_at && <p className="text-gray-400">{formatDateTime(c.approved_at)}</p>}
            </Td>
            <Td>
              {c.error && <p className="mb-1 text-xs text-red-700">{c.error}</p>}
              <JsonView value={c.result} label="Result" />
            </Td>
          </tr>
        ))}
      </tbody>
    </Table>
  );
}

function Header({ d }: { d: TicketDetail }) {
  const t = d.ticket;
  const reprocess = useReprocess();
  return (
    <div className="mb-6">
      <Link to="/tickets" className="text-sm text-blue-700 hover:underline">← Tickets</Link>
      <div className="mt-2 flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold text-gray-900">{t.subject}</h1>
          <p className="mt-1 text-sm text-gray-600">
            {t.requester_email ?? "No requester email"} · via {t.channel} · {formatDateTime(t.created_at)}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {RUNNING.has(t.status) && (
            <span className="flex items-center gap-2 text-sm text-gray-600">
              <span className="h-3 w-3 animate-spin rounded-full border-2 border-gray-300 border-t-blue-700" />
              Agents working
            </span>
          )}
          <StatusBadge status={t.status} />
          {REPROCESSABLE.has(t.status) && (
            <Button variant="secondary" disabled={reprocess.isPending} onClick={() => reprocess.mutate(t.id)}>
              Reprocess
            </Button>
          )}
        </div>
      </div>
      {reprocess.error && <div className="mt-2"><ErrorState error={reprocess.error} /></div>}
      <dl className="mt-4 grid grid-cols-2 gap-4 rounded-lg border border-gray-200 bg-white p-4 sm:grid-cols-3 lg:grid-cols-6">
        <Fact label="Intent">{t.intent ?? "–"}</Fact>
        <Fact label="Urgency"><UrgencyBadge urgency={t.urgency} /></Fact>
        <Fact label="Language">{t.language ?? "–"}</Fact>
        <Fact label="Confidence">{t.confidence === null ? "–" : formatPct(t.confidence)}</Fact>
        <Fact label="LLM cost">{formatUsd(t.total_cost_usd)}</Fact>
        <Fact label="External id">{t.external_id ?? "–"}</Fact>
      </dl>
    </div>
  );
}

export function TicketDetailPage() {
  const { id = "" } = useParams();
  const { data, error, isPending, refetch } = useTicket(id);

  if (isPending) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const t = data.ticket;
  const pending = data.tool_calls.filter((c) => c.status === "pending_approval");
  const awaiting = t.status === "awaiting_approval";

  return (
    <>
      <Header d={data} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="space-y-6">
          {awaiting && (
            <section className="rounded-lg border border-amber-300 bg-amber-50 p-4" aria-labelledby="approval-title">
              <h2 id="approval-title" className="text-sm font-semibold text-amber-950">
                <span aria-hidden>⏸ </span>Approval needed
              </h2>
              <p className="mb-3 mt-1 text-sm text-amber-950">
                The agent proposes {pending.length === 1 ? "this action" : "these actions"}. Nothing has
                happened yet; your decision applies to all of them.
              </p>
              <div className="mb-3 space-y-2">
                {pending.map((c) => <PendingAction key={c.id} call={c} />)}
              </div>
              <DecisionForm ticketId={t.id} />
            </section>
          )}
          <Card title="Conversation">
            <Conversation messages={data.messages} />
          </Card>
          {!awaiting && !RUNNING.has(t.status) && (
            <Card>
              <ReplyBox ticketId={t.id} />
            </Card>
          )}
          <Card title="Tool calls (audit log)" padded={false}>
            <ToolAudit calls={data.tool_calls} />
          </Card>
        </div>
        <Card title="Agent timeline" className="self-start">
          <AgentTimeline runs={data.agent_runs} />
          <p className="mt-4 text-xs text-gray-500">
            Status: {humanize(t.status)} · updated {formatDateTime(t.updated_at)}
          </p>
        </Card>
      </div>
    </>
  );
}
