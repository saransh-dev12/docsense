import type { ReactNode } from "react";

import { humanize } from "./format";

export function Notice({ tone, children }: { tone: "info" | "error" | "success"; children: ReactNode }) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <p className="status-line" role="status">
      {label}…
    </p>
  );
}

export function ErrorNotice({ message }: { message: string }) {
  return <Notice tone="error">{message}</Notice>;
}

export function Tag({ value, tone = "neutral" }: { value: string; tone?: "neutral" | "warn" | "good" }) {
  return <span className={`tag tag-${tone}`}>{humanize(value)}</span>;
}

export function Pager({
  offset,
  limit,
  total,
  onChange,
}: {
  offset: number;
  limit: number;
  total: number;
  onChange: (offset: number) => void;
}) {
  const first = total === 0 ? 0 : offset + 1;
  const last = Math.min(offset + limit, total);
  return (
    <nav className="pager" aria-label="Pages">
      <p>
        Showing {first} to {last} of {total}
      </p>
      <div className="pager-buttons">
        <button type="button" onClick={() => onChange(Math.max(0, offset - limit))} disabled={offset === 0}>
          Previous page
        </button>
        <button type="button" onClick={() => onChange(offset + limit)} disabled={offset + limit >= total}>
          Next page
        </button>
      </div>
    </nav>
  );
}

export function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {hint ? <p className="hint" id={`${id}-hint`}>{hint}</p> : null}
      {children}
    </div>
  );
}
