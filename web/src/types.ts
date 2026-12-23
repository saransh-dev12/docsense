// Response and request shapes, mirrored from src/docsense/api/schemas.py.

export interface Health {
  status: "ok";
  database: "ok";
  llm_provider: string;
  generation_model: string;
  embedding_model: string;
  admin_enabled: boolean;
  daily_call_cap: number;
}

export interface DocumentSummary {
  id: number;
  title: string;
  doc_type: string;
  classification_source: string;
  is_synthetic: boolean;
  injection_flagged: boolean;
  chunk_count: number;
  created_at: string;
  invoice_status: string | null;
}

export interface DocumentPage {
  items: DocumentSummary[];
  total: number;
}

export interface ChunkView {
  id: number;
  ordinal: number;
  section_title: string | null;
  text: string;
  quarantined: boolean;
  injection_signals: string[];
}

export interface InvoiceSummary {
  id: number;
  document_id: number;
  vendor_name: string | null;
  invoice_number: string | null;
  invoice_date: string | null;
  due_date: string | null;
  currency: string | null;
  subtotal: string | null;
  tax: string | null;
  total: string | null;
  status: string;
  confidence: number;
  duplicate_of_id: number | null;
}

export interface InvoiceLineView {
  position: number;
  description: string;
  quantity: string;
  unit_price: string;
  amount: string;
}

export interface InvoiceDetail extends InvoiceSummary {
  lines: InvoiceLineView[];
  field_provenance: Record<string, unknown>;
}

export interface DocumentDetail extends DocumentSummary {
  filename: string;
  content_type: string;
  size_bytes: number;
  page_count: number | null;
  classification_confidence: number;
  chunks: ChunkView[];
  invoice: InvoiceDetail | null;
  review_item_ids: number[];
}

export interface IngestResponse {
  document_id: number;
  deduplicated: boolean;
  doc_type: string;
  classification_source: string;
  invoice_status: string | null;
  review_item_id: number | null;
  review_reasons: string[];
  quarantined_chunks: number;
}

export interface InvoiceTotals {
  currency: string | null;
  count: number;
  total: string;
}

export interface InvoiceQueryResponse {
  totals: InvoiceTotals[];
  excluded_pending: number;
  items: InvoiceSummary[];
}

export interface ReviewItemView {
  id: number;
  document_id: number;
  document_title: string;
  status: string;
  reasons: string[];
  proposed: Record<string, unknown>;
  resolution: Record<string, unknown> | null;
  created_at: string;
  resolved_at: string | null;
}

export interface ReviewPage {
  items: ReviewItemView[];
  total: number;
}

export interface ReviewActionResponse {
  item: ReviewItemView;
  changes: Record<string, unknown>;
  remaining_reasons: string[];
  status: string;
}

export interface CitationView {
  id: string;
  kind: "chunk" | "invoice" | "query";
  document_id: number | null;
  document_title: string | null;
  section_title: string | null;
  snippet: string;
}

export interface AnswerResponse {
  status: "answered" | "refused";
  answer: string | null;
  citations: CitationView[];
  refusal_reason: string | null;
  dropped_citation_ids: string[];
  trace_ids: number[];
}

export interface AgentStepView {
  tool: string;
  args: Record<string, unknown>;
  ok: boolean;
  evidence_ids: string[];
  error: string | null;
}

export interface AgentResponse extends AnswerResponse {
  steps: AgentStepView[];
}

export interface TraceView {
  id: number;
  created_at: string;
  kind: string;
  provider: string;
  model: string;
  prompt_version: string;
  outcome: string;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_credits: number | null;
  latency_ms: number;
  tool_calls: Record<string, unknown>[];
  citations: string[];
  question: string | null;
  answer_preview: string | null;
  document_id: number | null;
  error_message: string | null;
}

export interface TracePage {
  items: TraceView[];
  total: number;
}

export interface InvoiceCorrectionBody {
  vendor_name?: string;
  invoice_number?: string;
  invoice_date?: string;
  due_date?: string;
  currency?: string;
  subtotal?: string;
  tax?: string;
  total?: string;
}
