import { useState } from "react";
import { Link, useSearchParams } from "react-router";

import { useTickets } from "../api/hooks";
import { CHANNELS, INTENTS, TICKET_STATUSES } from "../api/types";
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  inputClass,
  PageHeader,
  Spinner,
  StatusBadge,
  Table,
  Td,
  Th,
  UrgencyBadge,
} from "../components/ui";
import { formatPct, formatRelative, humanize } from "../lib/format";

const PAGE = 25;

function Select({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: readonly string[];
  onChange: (v: string) => void;
}) {
  return (
    <label className="text-sm">
      <span className="sr-only">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} className={`${inputClass} w-44`}>
        <option value="">All {label.toLowerCase()}</option>
        {options.map((o) => (
          <option key={o} value={o}>
            {humanize(o)}
          </option>
        ))}
      </select>
    </label>
  );
}

export function TicketsPage() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const intent = params.get("intent") ?? "";
  const channel = params.get("channel") ?? "";
  const q = params.get("q") ?? "";
  const offset = Number(params.get("offset") ?? 0);
  const [search, setSearch] = useState(q);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key !== "offset") next.delete("offset");
    setParams(next);
  };

  const { data, error, isPending, refetch, isFetching } = useTickets({
    status, intent, channel, q, limit: PAGE, offset,
  });

  return (
    <>
      <PageHeader
        title="Tickets"
        subtitle="Every ticket from email, chat, webhooks and the API."
        actions={
          <Link to="/new">
            <Button>New ticket</Button>
          </Link>
        }
      />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <Select label="Statuses" value={status} options={TICKET_STATUSES} onChange={(v) => set("status", v)} />
        <Select label="Intents" value={intent} options={INTENTS} onChange={(v) => set("intent", v)} />
        <Select label="Channels" value={channel} options={CHANNELS} onChange={(v) => set("channel", v)} />
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            set("q", search.trim());
          }}
        >
          <label className="sr-only" htmlFor="ticket-search">Search</label>
          <input
            id="ticket-search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search subject, body, email"
            className={`${inputClass} w-64`}
          />
          <Button type="submit" variant="secondary">Search</Button>
        </form>
        {isFetching && !isPending && <span className="text-xs text-gray-400">Updating…</span>}
      </div>

      <Card padded={false}>
        {isPending ? (
          <div className="px-4"><Spinner /></div>
        ) : error ? (
          <div className="p-4"><ErrorState error={error} onRetry={() => void refetch()} /></div>
        ) : data.items.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No tickets match">Try clearing the filters, or submit a new ticket.</EmptyState>
          </div>
        ) : (
          <>
            <Table>
              <thead className="bg-gray-50">
                <tr>
                  <Th>Subject</Th>
                  <Th>Channel</Th>
                  <Th>Status</Th>
                  <Th>Intent</Th>
                  <Th>Urgency</Th>
                  <Th align="right">Confidence</Th>
                  <Th>Created</Th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {data.items.map((t) => (
                  <tr key={t.id} className="hover:bg-gray-50">
                    <Td className="max-w-md">
                      <Link to={`/tickets/${t.id}`} className="font-medium text-blue-800 hover:underline">
                        {t.subject}
                      </Link>
                      <p className="truncate text-xs text-gray-500">{t.requester_email ?? "no requester email"}</p>
                    </Td>
                    <Td>{t.channel}</Td>
                    <Td><StatusBadge status={t.status} /></Td>
                    <Td>{t.intent ?? <span className="text-gray-400">–</span>}</Td>
                    <Td><UrgencyBadge urgency={t.urgency} /></Td>
                    <Td align="right">{t.confidence === null ? "–" : formatPct(t.confidence)}</Td>
                    <Td className="whitespace-nowrap text-gray-600">
                      <span title={new Date(t.created_at).toLocaleString()}>{formatRelative(t.created_at)}</span>
                    </Td>
                  </tr>
                ))}
              </tbody>
            </Table>
            <div className="flex items-center justify-between border-t border-gray-100 px-4 py-3 text-sm text-gray-600">
              <span>
                {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}
              </span>
              <div className="flex gap-2">
                <Button variant="secondary" disabled={offset === 0} onClick={() => set("offset", String(Math.max(0, offset - PAGE)))}>
                  Previous
                </Button>
                <Button variant="secondary" disabled={offset + PAGE >= data.total} onClick={() => set("offset", String(offset + PAGE))}>
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>
    </>
  );
}
