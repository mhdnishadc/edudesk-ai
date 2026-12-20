import { Link, useParams } from "react-router";

import { useEvalRun, useEvalRuns } from "../api/hooks";
import {
  Badge, Card, EmptyState, ErrorState, JsonView, PageHeader, Spinner, Table, Td, Th,
} from "../components/ui";
import { formatDateTime, formatPct } from "../lib/format";

export function EvalsPage() {
  const { data, error, isPending, refetch } = useEvalRuns();
  return (
    <>
      <PageHeader
        title="Evals"
        subtitle={<>Quality over time. Runs come from <code>edudesk eval agent</code> and <code>edudesk eval retrieval</code>.</>}
      />
      <Card padded={false}>
        {isPending ? (
          <div className="px-4"><Spinner /></div>
        ) : error ? (
          <div className="p-4"><ErrorState error={error} onRetry={() => void refetch()} /></div>
        ) : data.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No eval runs for this school">
              Run <code>edudesk eval agent --tenant &lt;slug&gt;</code> to score the golden tickets.
            </EmptyState>
          </div>
        ) : (
          <Table>
            <thead className="bg-gray-50">
              <tr>
                <Th>Suite</Th><Th>Run</Th><Th align="right">Cases</Th><Th align="right">Pass rate</Th>
                <Th align="right">Mean score</Th><Th>Commit</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {data.map((r) => (
                <tr key={`${r.run_id}-${r.suite}`} className="hover:bg-gray-50">
                  <Td><Badge tone="accent">{r.suite}</Badge></Td>
                  <Td>
                    <Link to={`/evals/${r.run_id}`} className="text-blue-800 hover:underline">
                      {formatDateTime(r.created_at)}
                    </Link>
                  </Td>
                  <Td align="right">{r.cases}</Td>
                  <Td align="right">{formatPct(r.pass_rate, 1)}</Td>
                  <Td align="right">{r.mean_score.toFixed(3)}</Td>
                  <Td className="font-mono text-xs text-gray-600">{r.git_sha?.slice(0, 8) ?? "–"}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}

export function EvalRunPage() {
  const { runId = "" } = useParams();
  const { data, error, isPending } = useEvalRun(runId);
  const passed = data?.filter((c) => c.passed).length ?? 0;
  return (
    <>
      <Link to="/evals" className="text-sm text-blue-700 hover:underline">← Evals</Link>
      <PageHeader
        title="Eval run"
        subtitle={data ? `${passed} of ${data.length} cases passed · run ${runId}` : `run ${runId}`}
      />
      <Card padded={false}>
        {isPending ? (
          <div className="px-4"><Spinner /></div>
        ) : error ? (
          <div className="p-4"><ErrorState error={error} /></div>
        ) : data.length === 0 ? (
          <div className="p-4"><EmptyState title="No results in this run" /></div>
        ) : (
          <Table>
            <thead className="bg-gray-50">
              <tr><Th>Case</Th><Th>Subject</Th><Th>Result</Th><Th align="right">Score</Th><Th>Details</Th></tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {data.map((c) => (
                <tr key={`${c.case}-${c.suite}`}>
                  <Td className="font-mono text-xs">{c.case}</Td>
                  <Td className="max-w-sm">{c.subject}</Td>
                  <Td>
                    {c.passed ? (
                      <Badge tone="good"><span aria-hidden>✓</span>passed</Badge>
                    ) : (
                      <Badge tone="critical"><span aria-hidden>✕</span>failed</Badge>
                    )}
                  </Td>
                  <Td align="right">{c.score.toFixed(2)}</Td>
                  <Td><JsonView value={c.details} label="Details" /></Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
