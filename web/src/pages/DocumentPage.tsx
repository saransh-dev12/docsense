import { Link, useParams } from "react-router-dom";

import { api } from "../api";
import { ErrorNotice, Loading, Notice, Tag } from "../components";
import { formatDate, formatDateTime, formatMoney, formatPercent, humanize } from "../format";
import { useAsync } from "../hooks";
import type { DocumentDetail, InvoiceDetail } from "../types";

function InvoiceBlock({ invoice }: { invoice: InvoiceDetail }) {
  return (
    <section aria-labelledby="invoice-heading" className="block">
      <h2 id="invoice-heading">Invoice</h2>
      <p>
        Status <Tag value={invoice.status} tone={invoice.status === "approved" ? "good" : "warn"} />{" "}
        Confidence {formatPercent(invoice.confidence)}
        {invoice.duplicate_of_id ? (
          <>
            {" "}
            <Tag value="possible duplicate" tone="warn" /> of invoice {invoice.duplicate_of_id}
          </>
        ) : null}
      </p>
      <dl className="facts">
        <div>
          <dt>Vendor</dt>
          <dd>{invoice.vendor_name ?? "Not stated"}</dd>
        </div>
        <div>
          <dt>Invoice number</dt>
          <dd>{invoice.invoice_number ?? "Not stated"}</dd>
        </div>
        <div>
          <dt>Invoice date</dt>
          <dd>{formatDate(invoice.invoice_date)}</dd>
        </div>
        <div>
          <dt>Due date</dt>
          <dd>{formatDate(invoice.due_date)}</dd>
        </div>
        <div>
          <dt>Subtotal</dt>
          <dd>{formatMoney(invoice.subtotal, invoice.currency)}</dd>
        </div>
        <div>
          <dt>Tax</dt>
          <dd>{formatMoney(invoice.tax, invoice.currency)}</dd>
        </div>
        <div>
          <dt>Total</dt>
          <dd>{formatMoney(invoice.total, invoice.currency)}</dd>
        </div>
      </dl>
      {invoice.lines.length > 0 ? (
        <div className="table-wrap">
          <table>
            <caption>Line items</caption>
            <thead>
              <tr>
                <th scope="col">Line</th>
                <th scope="col">Description</th>
                <th scope="col">Quantity</th>
                <th scope="col">Unit price</th>
                <th scope="col">Amount</th>
              </tr>
            </thead>
            <tbody>
              {invoice.lines.map((line) => (
                <tr key={line.position}>
                  <td>{line.position}</td>
                  <td>{line.description}</td>
                  <td>{line.quantity}</td>
                  <td>{line.unit_price}</td>
                  <td>{line.amount}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p>No line items were extracted.</p>
      )}
    </section>
  );
}

function DocumentBody({ doc }: { doc: DocumentDetail }) {
  return (
    <>
      <h1>{doc.title}</h1>
      <p>
        <Link to="/">Back to the library</Link>
      </p>

      {doc.injection_flagged ? (
        <Notice tone="info">
          This document contains text that looks like an instruction to the assistant. Sections
          flagged below are held back from every model; the rest is used normally.
        </Notice>
      ) : null}

      <dl className="facts">
        <div>
          <dt>Type</dt>
          <dd>{humanize(doc.doc_type)}</dd>
        </div>
        <div>
          <dt>Classified by</dt>
          <dd>{humanize(doc.classification_source)}</dd>
        </div>
        <div>
          <dt>File</dt>
          <dd>
            {doc.filename} ({doc.content_type}, {Math.ceil(doc.size_bytes / 1024)} KB
            {doc.page_count ? `, ${doc.page_count} pages` : ""})
          </dd>
        </div>
        <div>
          <dt>Added</dt>
          <dd>{formatDateTime(doc.created_at)}</dd>
        </div>
        <div>
          <dt>Synthetic sample</dt>
          <dd>{doc.is_synthetic ? "Yes: fictional business" : "No"}</dd>
        </div>
        <div>
          <dt>Review items</dt>
          <dd>{doc.review_item_ids.length > 0 ? doc.review_item_ids.join(", ") : "None"}</dd>
        </div>
      </dl>

      {doc.invoice ? <InvoiceBlock invoice={doc.invoice} /> : null}

      <section aria-labelledby="sections-heading" className="block">
        <h2 id="sections-heading">Text, section by section</h2>
        {doc.chunks.length === 0 ? <p>No text was extracted from this document.</p> : null}
        <ol className="chunks">
          {doc.chunks.map((chunk) => (
            <li key={chunk.id} id={`chunk-${chunk.id}`}>
              <h3>
                {chunk.section_title ?? "Untitled section"}{" "}
                <span className="muted">(section {chunk.ordinal + 1})</span>
              </h3>
              {chunk.quarantined ? (
                <p>
                  <Tag value="held back from models" tone="warn" /> Signals:{" "}
                  {chunk.injection_signals.map(humanize).join(", ")}
                </p>
              ) : null}
              <p className="chunk-text">{chunk.text}</p>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

export function DocumentPage() {
  const { id } = useParams();
  const documentId = Number(id);
  const valid = Number.isInteger(documentId) && documentId > 0;
  const [state] = useAsync(() => api.document(documentId), [documentId]);

  if (!valid) {
    return <ErrorNotice message="That document link is not valid." />;
  }
  if (state.status === "loading") {
    return <Loading label="Loading document" />;
  }
  if (state.status === "error") {
    return <ErrorNotice message={state.message} />;
  }
  return <DocumentBody doc={state.data} />;
}
