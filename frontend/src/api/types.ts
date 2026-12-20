// Mirrors the backend response models (src/edudesk/modules/*/schemas.py and api.py).

export type TicketStatus =
  | "received"
  | "processing"
  | "awaiting_approval"
  | "needs_review"
  | "resolved"
  | "escalated"
  | "failed";

export const TICKET_STATUSES: TicketStatus[] = [
  "received",
  "processing",
  "awaiting_approval",
  "needs_review",
  "resolved",
  "escalated",
  "failed",
];
export const INTENTS = ["billing", "technical", "general"] as const;
export const CHANNELS = ["webhook", "email", "chat", "api"] as const;

export type MessageRole = "customer" | "agent" | "human_agent" | "system";
export type ToolCallStatus = "pending_approval" | "approved" | "rejected" | "executed" | "failed";

export interface Me {
  tenant_id: string;
  slug: string;
  name: string | null;
}

export interface Ticket {
  id: string;
  subject: string;
  body: string;
  channel: string;
  requester_email: string | null;
  external_id: string | null;
  status: TicketStatus;
  intent: string | null;
  urgency: string | null;
  language: string | null;
  confidence: number | null;
  total_cost_usd: number;
  created_at: string;
  updated_at: string;
}

export interface TicketPage {
  items: Ticket[];
  total: number;
  limit: number;
  offset: number;
}

export interface Citation {
  source_uri: string;
  heading?: string | null;
  title?: string | null;
}

export interface Message {
  id: string;
  role: MessageRole;
  content: string;
  citations: Citation[];
  author: string | null;
  created_at: string;
}

export interface AgentRun {
  id: string;
  agent_name: string;
  provider: string | null;
  model: string | null;
  status: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number | null;
  output: Record<string, unknown> | null;
  error: string | null;
  started_at: string;
  finished_at: string | null;
}

export interface ToolCall {
  id: string;
  ticket_id: string | null;
  tool_name: string;
  arguments: Record<string, unknown>;
  result: Record<string, unknown> | null;
  side_effecting: boolean;
  status: ToolCallStatus;
  approved_by: string | null;
  approved_at: string | null;
  error: string | null;
  created_at: string;
}

export interface TicketDetail {
  ticket: Ticket;
  messages: Message[];
  agent_runs: AgentRun[];
  tool_calls: ToolCall[];
}

export interface TicketCreated {
  ticket: Ticket;
  created: boolean;
}

export interface Approval {
  tool_call: ToolCall;
  ticket: Ticket;
}

export interface AgentStat {
  agent: string;
  runs: number;
  avg_latency_ms: number | null;
  cost_usd: number;
  tokens: number;
}

export interface Stats {
  total_tickets: number;
  by_status: Record<string, number>;
  by_intent: Record<string, number>;
  by_channel: Record<string, number>;
  pending_approvals: number;
  resolved_without_human: number;
  total_cost_usd: number;
  avg_cost_per_ticket_usd: number;
  agents: AgentStat[];
  daily_volume: { day: string; tickets: number }[];
  jobs: Record<string, number>;
}

export interface KbDocument {
  document_id: string;
  source_uri: string;
  title: string;
  chunks: number;
  updated_at: string;
}

export type SearchMode = "hybrid" | "vector" | "fts";

export interface KbHit {
  chunk_id: string;
  source_uri: string;
  title: string;
  heading: string | null;
  content: string;
  score: number;
  vector_rank: number | null;
  fts_rank: number | null;
  citation: string;
}

export interface ToolSpec {
  name: string;
  description: string;
  side_effecting: boolean;
  parameters: JsonSchema;
}

export interface JsonSchema {
  properties?: Record<string, JsonSchemaProp>;
  required?: string[];
  [key: string]: unknown;
}

export interface JsonSchemaProp {
  type?: string;
  description?: string;
  enum?: unknown[];
  anyOf?: JsonSchemaProp[];
  default?: unknown;
  pattern?: string;
  [key: string]: unknown;
}

export interface EvalRun {
  run_id: string;
  suite: string;
  created_at: string;
  cases: number;
  pass_rate: number;
  mean_score: number;
  git_sha: string | null;
}

export interface EvalCaseResult {
  case: string;
  subject: string;
  suite: string;
  passed: boolean;
  score: number;
  details: Record<string, unknown>;
}
