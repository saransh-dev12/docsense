import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useAdmin } from "../auth";
import { ErrorNotice, Field, Loading, Notice, Tag } from "../components";
import { humanize } from "../format";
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
  return `Proposed total ${total} ${fieldText(fields, "currency")}`.trim();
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
    <form onSubmit={submit} className="stack correct-form" aria-label={`Correct fields for review ${item.id}`}>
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
      <div>
        <button type="submit" disabled={busy}>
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
    <article className="review-card" aria-labelledby={`review-${item.id}`}>
      <h2 id={`review-${item.id}`}>
        <Link to={`/documents/${item.document_id}`}>{item.document_title}</Link>
      </h2>
      <p>
        <Tag value={item.status} tone={item.status === "open" ? "warn" : "good"} /> {proposedSummary(item)}
      </p>
      <p>Reasons: {item.reasons.length > 0 ? item.reasons.map(humanize).join(", ") : "none"}</p>
      {item.status === "open" && canAct ? (
        <div className="review-actions">
          <button type="button" onClick={approve} disabled={busy} aria-label={`Approve ${item.document_title}`}>
            Approve as proposed
          </button>
          <details>
            <summary>Correct fields</summary>
            <CorrectForm item={item} onDone={onDone} />
          </details>
        </div>
      ) : null}
      {item.status === "open" && !canAct ? (
        <p className="muted">
          <Link to="/admin">Sign in as admin</Link> to approve or correct this item.
        </p>
      ) : null}
      {error ? <ErrorNotice message={error} /> : null}
    </article>
  );
}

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
      <h1>Review queue</h1>
      <p>
        Invoices the extractor could not approve on its own, with the reasons. A person approves the
        proposal or corrects the fields.
      </p>

      <Field id="review-status" label="Show">
        <select id="review-status" value={status} onChange={(e) => setStatus(e.target.value as ReviewStatus)}>
          {STATUSES.map((value) => (
            <option key={value} value={value}>
              {humanize(value)}
            </option>
          ))}
        </select>
      </Field>

      {!signedIn ? (
        <Notice tone="info">
          Viewing is public. <Link to="/admin">Sign in as admin</Link> to approve or correct items.
        </Notice>
      ) : null}
      <div aria-live="polite">{message ? <Notice tone="success">{message}</Notice> : null}</div>

      {state.status === "loading" ? <Loading label="Loading review items" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} /> : null}
      {state.status === "ready" ? (
        <>
          <p className="status-line">{state.data.total} items</p>
          {state.data.items.length === 0 ? <p>Nothing here.</p> : null}
          <div className="stack">
            {state.data.items.map((item) => (
              <ReviewCard key={item.id} item={item} canAct={signedIn} onDone={done} />
            ))}
          </div>
        </>
      ) : null}
    </>
  );
}
