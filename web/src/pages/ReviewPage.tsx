import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useAdmin } from "../auth";
import { EmptyState, ErrorNotice, Field, Loading, Notice, PageHead, Tag } from "../components";
import { formatMoney, humanize } from "../format";
import { messageOf, useAsync } from "../hooks";
import type { InvoiceCorrectionBody, ReviewItemView } from "../types";

const STATUSES = ["open", "approved", "corrected"] as const;
type ReviewStatus = (typeof STATUSES)[number];

const CORRECTABLE: { key: keyof InvoiceCorrectionBody; label: string }[] = [
  { key: "vendor_name", label: "Vendor name" },
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date (YYYY-MM-DD)" },
  { key: "due_date", label: "Due date (YYYY-MM-DD)" },
  { key: "currency", label: "Currency (three letters)" },
  { key: "subtotal", label: "Subtotal" },
  { key: "tax", label: "Tax" },
  { key: "total", label: "Total" },
];

// The API nests the extracted values under proposed.invoice.fields.
function proposedFields(item: ReviewItemView): Record<string, unknown> {
  const invoice = item.proposed["invoice"] as { fields?: Record<string, unknown> } | undefined;
  return invoice?.fields ?? {};
}

function fieldText(fields: Record<string, unknown>, key: string): string {
  const value = fields[key];
  return typeof value === "string" ? value : "";
}

function proposedSummary(item: ReviewItemView): string {
  const fields = proposedFields(item);
  const total = fieldText(fields, "total");
  if (!total) {
    return item.proposed["invoice"] ? "No total was proposed" : "Not an invoice";
  }
  return `Proposed total ${formatMoney(total, fieldText(fields, "currency") || null)}`;
}

function CorrectForm({ item, onDone }: { item: ReviewItemView; onDone: (message: string) => void }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body: InvoiceCorrectionBody = {};
    for (const { key } of CORRECTABLE) {
      const value = (values[key] ?? "").trim();
      if (value) {
        body[key] = key === "currency" ? value.toUpperCase() : value;
      }
    }
    if (Object.keys(body).length === 0) {
      setError("Fill in at least one field to correct. Blank fields are left unchanged.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = await api.correct(item.id, body);
      const remaining = response.remaining_reasons;
      onDone(
        remaining.length === 0
          ? `Corrected. The invoice is approved.`
          : `Corrected. Still needs review: ${remaining.map(humanize).join(", ")}.`,
      );
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="correct-form" aria-label={`Correct fields for review ${item.id}`}>
      <p className="hint">Only the fields you fill in are changed. Every correction is recorded.</p>
      {CORRECTABLE.map(({ key, label }) => (
        <Field key={key} id={`correct-${item.id}-${key}`} label={label}>
          <input
            id={`correct-${item.id}-${key}`}
            value={values[key] ?? ""}
            placeholder={fieldText(proposedFields(item), key)}
            onChange={(event) => setValues({ ...values, [key]: event.target.value })}
            maxLength={200}
          />
        </Field>
      ))}
      {error ? <ErrorNotice message={error} /> : null}
      <div className="correct-actions">
        <button type="submit" className="button-primary" disabled={busy}>
          {busy ? "Saving…" : "Save correction"}
        </button>
      </div>
    </form>
  );
}

function ReviewCard({
  item,
  canAct,
  onDone,
}: {
  item: ReviewItemView;
  canAct: boolean;
  onDone: (message: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function approve() {
    setBusy(true);
    setError(null);
    try {
      await api.approve(item.id);
      onDone(`Approved review ${item.id}.`);
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="review-item">
      <article aria-labelledby={`review-${item.id}`}>
        <div className="review-summary">
          <div>
            <h2 id={`review-${item.id}`}>
              <Link to={`/documents/${item.document_id}`}>{item.document_title}</Link>
            </h2>
            <p className="review-reasons">
              Reasons: {item.reasons.length > 0 ? item.reasons.map(humanize).join(", ") : "none"}
            </p>
          </div>
          <p className="review-total">{proposedSummary(item)}</p>
          <Tag value={item.status} tone={item.status === "open" ? "warn" : "good"} />
        </div>
        {item.status === "open" && canAct ? (
          <div className="review-actions">
            <button
              type="button"
              className="button-small"
              onClick={approve}
              disabled={busy}
              aria-label={`Approve ${item.document_title}`}
            >
              Approve as proposed
            </button>
            <details>
              <summary>Correct fields</summary>
              <CorrectForm item={item} onDone={onDone} />
            </details>
          </div>
        ) : null}
        {error ? <ErrorNotice message={error} /> : null}
      </article>
    </li>
  );
}

const EMPTY: Record<ReviewStatus, { title: string; detail: string }> = {
  open: { title: "Nothing is waiting", detail: "Every extracted invoice passed its checks or has been handled." },
  approved: { title: "Nothing approved yet", detail: "Invoices a person approves as proposed appear here." },
  corrected: { title: "Nothing corrected yet", detail: "Invoices a person corrects appear here, with each change recorded." },
};

export function ReviewPage() {
  const { signedIn } = useAdmin();
  const [status, setStatus] = useState<ReviewStatus>("open");
  const [message, setMessage] = useState<string | null>(null);
  const [state, reload] = useAsync(() => api.reviews(status), [status]);

  function done(text: string) {
    setMessage(text);
    reload();
  }

  return (
    <>
      <PageHead
        title="Review queue"
        aside={
          <div className="segmented" role="group" aria-label="Show">
            {STATUSES.map((value) => (
              <button
                key={value}
                type="button"
                aria-pressed={status === value}
                onClick={() => {
                  setStatus(value);
                  setMessage(null);
                }}
              >
                {humanize(value)}
              </button>
            ))}
          </div>
        }
      >
        Invoices the extractor would not approve on its own, with the reasons. A person approves the
        proposal or corrects the fields.
      </PageHead>

      {!signedIn ? (
        <Notice tone="info">
          <span>
            Viewing is public. <Link to="/admin">Sign in as admin</Link> to approve or correct items.
          </span>
        </Notice>
      ) : null}
      <div aria-live="polite">{message ? <Notice tone="success">{message}</Notice> : null}</div>

      {state.status === "loading" ? <Loading label="Loading review items" shape="cards" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} onRetry={reload} /> : null}
      {state.status === "ready" && state.data.items.length === 0 ? (
        <EmptyState title={EMPTY[status].title}>{EMPTY[status].detail}</EmptyState>
      ) : null}
      {state.status === "ready" && state.data.items.length > 0 ? (
        <>
          <p className="status-line">
            {state.data.total} {state.data.total === 1 ? "item" : "items"}
          </p>
          <ul className="panel review-list">
            {state.data.items.map((item) => (
              <ReviewCard key={item.id} item={item} canAct={signedIn} onDone={done} />
            ))}
          </ul>
        </>
      ) : null}
    </>
  );
}
