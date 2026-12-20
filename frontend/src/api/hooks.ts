import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api } from "./client";
import type {
  Approval,
  EvalCaseResult,
  EvalRun,
  KbDocument,
  KbHit,
  Me,
  Message,
  SearchMode,
  Stats,
  TicketCreated,
  TicketDetail,
  TicketPage,
  ToolSpec,
} from "./types";

const ACTIVE = new Set(["received", "processing"]);

export const useMe = () => useQuery({ queryKey: ["me"], queryFn: () => api<Me>("/me") });

export const useStats = (days = 14) =>
  useQuery({
    queryKey: ["stats", days],
    queryFn: () => api<Stats>("/stats", { params: { days } }),
    refetchInterval: 5000,
  });

export interface TicketQuery {
  status?: string;
  intent?: string;
  channel?: string;
  q?: string;
  limit: number;
  offset: number;
}

export const useTickets = (query: TicketQuery) =>
  useQuery({
    queryKey: ["tickets", query],
    queryFn: () => api<TicketPage>("/tickets", { params: { ...query } }),
    placeholderData: keepPreviousData,
    refetchInterval: 5000,
  });

export const useTicket = (id: string) =>
  useQuery({
    queryKey: ["ticket", id],
    queryFn: () => api<TicketDetail>(`/tickets/${id}`),
    // Poll fast while the workflow is running, slowly otherwise (approvals elsewhere).
    refetchInterval: (q) => (q.state.data && ACTIVE.has(q.state.data.ticket.status) ? 1500 : 8000),
  });

export const useApprovals = () =>
  useQuery({
    queryKey: ["approvals"],
    queryFn: () => api<Approval[]>("/approvals"),
    refetchInterval: 5000,
  });

export const useKbDocuments = () =>
  useQuery({ queryKey: ["kb", "documents"], queryFn: () => api<KbDocument[]>("/kb/documents") });

export const useKbSearch = (q: string, k: number, mode: SearchMode) =>
  useQuery({
    queryKey: ["kb", "search", q, k, mode],
    queryFn: () => api<KbHit[]>("/kb/search", { params: { q, k, mode } }),
    enabled: q.trim().length > 0,
  });

export const useTools = () =>
  useQuery({ queryKey: ["tools"], queryFn: () => api<ToolSpec[]>("/tools"), staleTime: 60_000 });

export const useEvalRuns = () =>
  useQuery({ queryKey: ["evals"], queryFn: () => api<EvalRun[]>("/evals/runs") });

export const useEvalRun = (runId: string) =>
  useQuery({
    queryKey: ["evals", runId],
    queryFn: () => api<EvalCaseResult[]>(`/evals/runs/${runId}`),
  });

function useInvalidateTickets() {
  const qc = useQueryClient();
  return (id?: string) => {
    if (id) void qc.invalidateQueries({ queryKey: ["ticket", id] });
    void qc.invalidateQueries({ queryKey: ["tickets"] });
    void qc.invalidateQueries({ queryKey: ["approvals"] });
    void qc.invalidateQueries({ queryKey: ["stats"] });
  };
}

export function useCreateTicket() {
  const invalidate = useInvalidateTickets();
  return useMutation({
    mutationFn: (body: {
      subject: string;
      body: string;
      requester_email?: string;
      channel: "chat" | "api";
    }) => api<TicketCreated>("/tickets", { method: "POST", body }),
    onSuccess: (r) => invalidate(r.ticket.id),
  });
}

export function useDecision() {
  const invalidate = useInvalidateTickets();
  return useMutation({
    mutationFn: (v: { ticketId: string; approve: boolean; note?: string }) =>
      api<{ status: string }>(`/tickets/${v.ticketId}/decision`, {
        method: "POST",
        body: { approve: v.approve, note: v.note || null },
      }),
    onSettled: (_d, _e, v) => invalidate(v.ticketId),
  });
}

export function useReply() {
  const invalidate = useInvalidateTickets();
  return useMutation({
    mutationFn: (v: { ticketId: string; content: string; resolve: boolean }) =>
      api<Message>(`/tickets/${v.ticketId}/reply`, {
        method: "POST",
        body: { content: v.content, resolve: v.resolve },
      }),
    onSettled: (_d, _e, v) => invalidate(v.ticketId),
  });
}

export function useReprocess() {
  const invalidate = useInvalidateTickets();
  return useMutation({
    mutationFn: (ticketId: string) =>
      api<{ status: string }>(`/tickets/${ticketId}/reprocess`, { method: "POST" }),
    onSettled: (_d, _e, id) => invalidate(id),
  });
}
