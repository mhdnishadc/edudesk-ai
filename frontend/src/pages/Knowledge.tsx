import { useState, type FormEvent } from "react";

import { useKbDocuments, useKbSearch } from "../api/hooks";
import type { SearchMode } from "../api/types";
import {
  Button, Card, EmptyState, ErrorState, inputClass, PageHeader, Spinner, Table, Td, Th,
} from "../components/ui";
import { formatDateTime } from "../lib/format";

export function KnowledgePage() {
  const docs = useKbDocuments();
  const [draft, setDraft] = useState("fee paid but still showing pending");
  const [query, setQuery] = useState({ q: "", k: 5, mode: "hybrid" as SearchMode });
  const [k, setK] = useState(5);
  const [mode, setMode] = useState<SearchMode>("hybrid");
  const search = useKbSearch(query.q, query.k, query.mode);

  function submit(e: FormEvent) {
    e.preventDefault();
    setQuery({ q: draft.trim(), k, mode });
  }

  return (
    <>
      <PageHeader title="Knowledge base" subtitle="Articles the agents answer from, and a playground for the hybrid retriever." />
      <Card title="Search playground">
        <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
          <label className="min-w-64 flex-1 text-sm">
            <span className="mb-1 block font-medium text-gray-800">Query</span>
            <input value={draft} onChange={(e) => setDraft(e.target.value)} className={inputClass} />
          </label>
          <label className="text-sm">
            <span className="mb-1 block font-medium text-gray-800">Mode</span>
            <select value={mode} onChange={(e) => setMode(e.target.value as SearchMode)} className={`${inputClass} w-32`}>
              <option value="hybrid">hybrid (RRF)</option>
              <option value="vector">vector</option>
              <option value="fts">full-text</option>
            </select>
          </label>
          <label className="text-sm">
            <span className="mb-1 block font-medium text-gray-800">Top k</span>
            <input type="number" min={1} max={20} value={k} onChange={(e) => setK(Number(e.target.value))} className={`${inputClass} w-20`} />
          </label>
          <Button type="submit" disabled={!draft.trim()}>Search</Button>
        </form>
        <div className="mt-4">
          {!query.q ? (
            <p className="text-sm text-gray-500">Run a search to see ranked chunks with their vector and full-text ranks.</p>
          ) : search.isPending ? (
            <Spinner label="Searching" />
          ) : search.error ? (
            <ErrorState error={search.error} />
          ) : search.data.length === 0 ? (
            <EmptyState title="No matching chunks" />
          ) : (
            <ol className="space-y-3">
              {search.data.map((h, i) => (
                <li key={h.chunk_id} className="rounded-md border border-gray-200 p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-gray-900">
                      {i + 1}. {h.title}
                      {h.heading && <span className="font-normal text-gray-600"> › {h.heading}</span>}
                    </p>
                    <p className="text-xs tabular-nums text-gray-600">
                      score {h.score.toFixed(4)} · vector #{h.vector_rank ?? "–"} · full-text #{h.fts_rank ?? "–"}
                    </p>
                  </div>
                  <p className="mt-0.5 font-mono text-xs text-gray-500">{h.citation}</p>
                  <p className="mt-2 line-clamp-4 whitespace-pre-wrap text-sm text-gray-700">{h.content}</p>
                </li>
              ))}
            </ol>
          )}
        </div>
      </Card>

      <Card title="Documents" className="mt-6" padded={false}>
        {docs.isPending ? (
          <div className="px-4"><Spinner /></div>
        ) : docs.error ? (
          <div className="p-4"><ErrorState error={docs.error} /></div>
        ) : docs.data.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No documents">Ingest articles with <code>edudesk kb ingest --tenant …</code>.</EmptyState>
          </div>
        ) : (
          <Table>
            <thead className="bg-gray-50">
              <tr><Th>Title</Th><Th>Source</Th><Th align="right">Chunks</Th><Th>Updated</Th></tr>
            </thead>
            <tbody className="divide-y divide-gray-100">
              {docs.data.map((d) => (
                <tr key={d.document_id}>
                  <Td className="font-medium">{d.title}</Td>
                  <Td className="font-mono text-xs text-gray-600">{d.source_uri}</Td>
                  <Td align="right">{d.chunks}</Td>
                  <Td className="text-gray-600">{formatDateTime(d.updated_at)}</Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
