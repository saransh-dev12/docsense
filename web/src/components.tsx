import type { ReactNode } from "react";

import { humanize } from "./format";

export function Notice({ tone, children }: { tone: "info" | "error" | "success"; children: ReactNode }) {
  return (
    <div className={`notice notice-${tone}`} role={tone === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

/** A placeholder in the shape of what is coming, so the page does not jump when data lands. */
export function Loading({
  label = "Loading",
  shape = "table",
}: {
  label?: string;
  shape?: "table" | "cards" | "answer";
}) {
  const rows = { table: 8, cards: 4, answer: 4 }[shape];
  return (
    <div className={`skeleton skeleton-${shape}`} role="status">
      <p className="skeleton-label">{label}…</p>
      {Array.from({ length: rows }, (_, index) => (
        <span key={index} className="bone" aria-hidden="true" />
      ))}
    </div>
  );
}

export function ErrorNotice({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Notice tone="error">
      <span>{message}</span>
      {onRetry ? (
        <button type="button" className="button-small" onClick={onRetry}>
          Retry
        </button>
      ) : null}
    </Notice>
  );
}

export type Tone = "neutral" | "warn" | "good" | "bad" | "info";

/** A state shown as a small dot and a word. */
export function Tag({ value, tone = "neutral" }: { value: string; tone?: Tone }) {
  return <span className={`tag tag-${tone}`}>{humanize(value)}</span>;
}

export function PageHead({
  title,
  children,
  aside,
}: {
  title: string;
  children?: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {children ? <p className="lede">{children}</p> : null}
      </div>
      {aside ? <div className="page-head-aside">{aside}</div> : null}
    </header>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty-title">{title}</p>
      {children ? <p>{children}</p> : null}
    </div>
  );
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
      {total > limit || offset > 0 ? (
        <div className="pager-buttons">
          <button
            type="button"
            className="button-small"
            onClick={() => onChange(Math.max(0, offset - limit))}
            disabled={offset === 0}
          >
            Previous page
          </button>
          <button
            type="button"
            className="button-small"
            onClick={() => onChange(offset + limit)}
            disabled={offset + limit >= total}
          >
            Next page
          </button>
        </div>
      ) : null}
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
      {children}
      {hint ? (
        <p className="hint" id={`${id}-hint`}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** A sheet of paper with one line marked: the cited passage. */
export function LogoMark() {
  return (
    <svg className="logo-mark" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <path className="logo-sheet" d="M5 2.5h10l4 4v15H5z" />
      <path className="logo-highlight" d="M7.5 11h9v3.4h-9z" />
      <path className="logo-lines" d="M8 8h6M8 12.7h8M8 17.4h5" />
    </svg>
  );
}
