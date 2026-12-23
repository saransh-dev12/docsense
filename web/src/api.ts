import type {
  AgentResponse,
  AnswerResponse,
  DocumentDetail,
  DocumentPage,
  Health,
  IngestResponse,
  InvoiceCorrectionBody,
  InvoiceQueryResponse,
  ReviewActionResponse,
  ReviewItemView,
  ReviewPage,
  TracePage,
  TraceView,
} from "./types";

const TOKEN_KEY = "docsense.adminToken";

/**
 * The admin token lives for this browser tab only (sessionStorage), never in localStorage.
 *
 * Inside another site's frame, a browser that blocks all site data throws on any storage access.
 * The app must still load there, so the token then lasts only until the page is reloaded.
 */
export function readToken(): string {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY) ?? "";
  } catch {
    return "";
  }
}

export function writeToken(token: string): void {
  try {
    if (token) {
      window.sessionStorage.setItem(TOKEN_KEY, token);
    } else {
      window.sessionStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // The caller keeps the token in React state.
  }
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

type Query = Record<string, string | number | boolean | undefined>;

interface RequestOptions {
  method?: "GET" | "POST";
  query?: Query;
  body?: unknown;
  formData?: FormData;
  admin?: boolean;
}

function buildPath(path: string, query: Query | undefined): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== "") {
      params.set(key, String(value));
    }
  }
  const suffix = params.toString();
  return suffix ? `/api${path}?${suffix}` : `/api${path}`;
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const data: unknown = await response.json();
    if (typeof data === "object" && data !== null && "detail" in data) {
      const detail = (data as { detail: unknown }).detail;
      if (typeof detail === "string") {
        return detail;
      }
      if (Array.isArray(detail)) {
        return detail
          .map((item: unknown) =>
            typeof item === "object" && item !== null && "msg" in item
              ? String((item as { msg: unknown }).msg)
              : "invalid value",
          )
          .join("; ");
      }
    }
  } catch {
    // Not JSON: fall through to the status text.
  }
  return response.statusText || `The request failed with status ${response.status}.`;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  const token = readToken();
  if (options.admin && !token) {
    throw new ApiError(401, "Enter the admin token to make changes.");
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let response: Response;
  try {
    response = await fetch(buildPath(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body,
    });
  } catch {
    throw new ApiError(0, "The server could not be reached. Check your connection and retry.");
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response));
  }
  return (await response.json()) as T;
}

export type DocumentQuery = {
  doc_type?: string;
  q?: string;
  limit?: number;
  offset?: number;
};

export type InvoiceQuery = {
  vendor?: string;
  status?: string;
  currency?: string;
  min_total?: string;
  max_total?: string;
  limit?: number;
};

export type TraceQuery = {
  kind?: string;
  outcome?: string;
  limit?: number;
  offset?: number;
};

export const api = {
  health: () => request<Health>("/health"),

  documents: (query: DocumentQuery) => request<DocumentPage>("/documents", { query }),
  document: (id: number) => request<DocumentDetail>(`/documents/${id}`),
  upload: (file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return request<IngestResponse>("/documents", { method: "POST", formData, admin: true });
  },

  invoices: (query: InvoiceQuery) => request<InvoiceQueryResponse>("/invoices", { query }),

  ask: (question: string) =>
    request<AnswerResponse>("/ask", { method: "POST", body: { question } }),
  agent: (question: string) =>
    request<AgentResponse>("/agent", { method: "POST", body: { question } }),

  reviews: (status: string) =>
    request<ReviewPage>("/review", { query: { status, limit: 50 } }),
  approve: (id: number) =>
    request<ReviewActionResponse>(`/review/${id}/approve`, { method: "POST", admin: true }),
  correct: (id: number, body: InvoiceCorrectionBody) =>
    request<ReviewActionResponse>(`/review/${id}/correct`, {
      method: "POST",
      body,
      admin: true,
    }),
  reviewItem: (id: number) => request<ReviewItemView>(`/review/${id}`),

  traces: (query: TraceQuery) => request<TracePage>("/traces", { query }),
  trace: (id: number) => request<TraceView>(`/traces/${id}`),
};
