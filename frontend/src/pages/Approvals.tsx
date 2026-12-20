import { Link } from "react-router";

import { useApprovals } from "../api/hooks";
import type { Approval } from "../api/types";
import { DecisionForm, PendingAction } from "../components/ApprovalActions";
import { Card, EmptyState, ErrorState, PageHeader, Spinner, UrgencyBadge } from "../components/ui";
import { formatRelative } from "../lib/format";

export function ApprovalsPage() {
  const { data, error, isPending, refetch } = useApprovals();

  const groups = new Map<string, Approval[]>();
  for (const a of data ?? []) {
    const list = groups.get(a.ticket.id) ?? [];
    list.push(a);
    groups.set(a.ticket.id, list);
  }

  return (
    <>
      <PageHeader
        title="Approvals"
        subtitle="Refunds and fee changes the agents proposed. Nothing happens until someone approves."
      />
      {isPending ? (
        <Spinner />
      ) : error ? (
        <ErrorState error={error} onRetry={() => void refetch()} />
      ) : groups.size === 0 ? (
        <EmptyState title="No pending approvals">New requests appear here automatically.</EmptyState>
      ) : (
        <div className="space-y-4">
          {[...groups.values()].map((items) => {
            const t = items[0]!.ticket;
            return (
              <Card
                key={t.id}
                title={
                  <Link to={`/tickets/${t.id}`} className="text-blue-800 hover:underline">
                    {t.subject}
                  </Link>
                }
                actions={
                  <div className="flex items-center gap-2 text-xs text-gray-500">
                    <UrgencyBadge urgency={t.urgency} />
                    {t.requester_email ?? "no email"} · {formatRelative(t.created_at)}
                  </div>
                }
              >
                <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
                  <div className="space-y-2">
                    {items.map((a) => <PendingAction key={a.tool_call.id} call={a.tool_call} />)}
                  </div>
                  <div>
                    <p className="mb-2 line-clamp-4 text-sm text-gray-600">{t.body}</p>
                    <DecisionForm ticketId={t.id} />
                  </div>
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </>
  );
}
