import { Link } from "react-router";

import { useStats } from "../api/hooks";
import { BarList, StatTile, VolumeChart } from "../components/charts";
import { Badge, Card, ErrorState, PageHeader, Spinner, Table, Td, Th } from "../components/ui";
import { formatInt, formatMs, formatPct, formatUsd, humanize } from "../lib/format";

const DAYS = 14;
const JOB_ORDER = ["queued", "running", "succeeded", "dead"];

export function DashboardPage() {
  const { data, error, isPending, refetch } = useStats(DAYS);

  if (isPending) return <Spinner />;
  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;

  const resolved = data.by_status.resolved ?? 0;
  const dead = data.jobs.dead ?? 0;

  return (
    <>
      <PageHeader title="Dashboard" subtitle="Live view of the support desk. Refreshes every 5 seconds." />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile label="Total tickets" value={formatInt(data.total_tickets)} hint={`${formatInt(resolved)} resolved`} />
        <StatTile
          label="Resolved without a human"
          value={formatInt(data.resolved_without_human)}
          hint={
            data.total_tickets
              ? `${formatPct(data.resolved_without_human / data.total_tickets)} of all tickets`
              : "No tickets yet"
          }
        />
        <Link to="/approvals" className="rounded-lg focus-visible:outline-2">
          <StatTile
            label="Pending approvals"
            value={formatInt(data.pending_approvals)}
            hint={data.pending_approvals ? "Actions waiting for a finance admin →" : "Nothing waiting"}
            emphasis={data.pending_approvals ? "warning" : undefined}
          />
        </Link>
        <StatTile
          label="Avg cost per ticket"
          value={formatUsd(data.avg_cost_per_ticket_usd)}
          hint={`${formatUsd(data.total_cost_usd)} LLM spend in total`}
        />
      </div>

      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card title={`Tickets per day (last ${DAYS} days)`} className="lg:col-span-2">
          <VolumeChart data={data.daily_volume} days={DAYS} />
        </Card>
        <Card title="Job queue">
          <ul className="space-y-2 text-sm">
            {JOB_ORDER.map((s) => {
              const n = data.jobs[s] ?? 0;
              return (
                <li key={s} className="flex items-center justify-between">
                  <span className="text-gray-700">{humanize(s)}</span>
                  {s === "dead" && n > 0 ? (
                    <Badge tone="critical">
                      <span aria-hidden>▲</span>
                      {n} dead-lettered
                    </Badge>
                  ) : (
                    <span className="tabular-nums text-gray-900">{formatInt(n)}</span>
                  )}
                </li>
              );
            })}
          </ul>
          {dead > 0 && (
            <p className="mt-3 text-xs text-gray-600">
              Dead-lettered tickets are escalated to a human automatically. Retry with{" "}
              <code className="rounded bg-gray-100 px-1">POST /v1/jobs/&#123;id&#125;/retry</code>.
            </p>
          )}
        </Card>
      </div>

      <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card title="By status">
          <BarList data={data.by_status} />
        </Card>
        <Card title="By intent">
          <BarList data={data.by_intent} />
        </Card>
        <Card title="By channel">
          <BarList data={data.by_channel} />
        </Card>
      </div>

      <Card title="Agents" className="mt-6" padded={false}>
        {data.agents.length === 0 ? (
          <p className="p-4 text-sm text-gray-500">No agent runs yet.</p>
        ) : (
          <Table>
            <thead className="bg-gray-50">
              <tr>
                <Th>Agent</Th>
                <Th align="right">Runs</Th>
                <Th align="right">Avg latency</Th>
                <Th align="right">Tokens</Th>
                <Th align="right">Cost</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {data.agents.map((a) => (
                <tr key={a.agent}>
                  <Td className="font-medium">{a.agent}</Td>
                  <Td align="right">{formatInt(a.runs)}</Td>
                  <Td align="right">{formatMs(a.avg_latency_ms)}</Td>
                  <Td align="right">{formatInt(a.tokens)}</Td>
                  <Td align="right">{formatUsd(a.cost_usd)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
