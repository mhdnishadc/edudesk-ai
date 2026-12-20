import { useState } from "react";

import { useDecision } from "../api/hooks";
import type { ToolCall } from "../api/types";
import { humanize } from "../lib/format";
import { Button, ErrorState, inputClass } from "./ui";

export function ArgumentList({ args }: { args: Record<string, unknown> }) {
  const entries = Object.entries(args).filter(([k]) => k !== "reason");
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-gray-500">{humanize(k)}</dt>
          <dd className="font-mono text-gray-900">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function PendingAction({ call }: { call: ToolCall }) {
  const reason = (call.arguments.reason ?? call.result?.rationale) as string | undefined;
  return (
    <div className="rounded-md border border-amber-200 bg-white p-3">
      <p className="mb-2 text-sm font-semibold text-gray-900">
        {call.tool_name === "issue_refund" ? "Refund" : "Fee record change"}{" "}
        <span className="font-mono text-xs font-normal text-gray-500">{call.tool_name}</span>
      </p>
      <ArgumentList args={call.arguments} />
      {reason && <p className="mt-2 text-sm text-gray-700"><span className="text-gray-500">Reason:</span> {reason}</p>}
    </div>
  );
}

/** Approve/Reject applies to every pending action of the ticket at once: the
 * workflow resumes with one decision. */
export function DecisionForm({ ticketId, compact = false }: { ticketId: string; compact?: boolean }) {
  const decision = useDecision();
  const [note, setNote] = useState("");

  const decide = (approve: boolean) => {
    if (!approve && !window.confirm("Reject these actions? The ticket goes to a human for a reply.")) return;
    decision.mutate({ ticketId, approve, note: note.trim() || undefined });
  };

  if (decision.isSuccess) {
    return <p className="text-sm text-gray-700">Decision recorded. The agent is resuming…</p>;
  }
  return (
    <div className="space-y-2">
      {!compact && (
        <>
          <label htmlFor={`note-${ticketId}`} className="block text-sm font-medium text-gray-800">
            Note (optional)
          </label>
          <input
            id={`note-${ticketId}`}
            value={note}
            maxLength={1000}
            onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. verified both references in the gateway"
            className={inputClass}
          />
        </>
      )}
      <div className="flex gap-2">
        <Button onClick={() => decide(true)} disabled={decision.isPending}>
          Approve
        </Button>
        <Button variant="danger" onClick={() => decide(false)} disabled={decision.isPending}>
          Reject
        </Button>
      </div>
      {decision.error && <ErrorState error={decision.error} />}
    </div>
  );
}
