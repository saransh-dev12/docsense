import { Fragment, useEffect } from "react";
import { Link, useLocation, useParams } from "react-router-dom";

import { api } from "../api";
import { ErrorNotice, Loading, Notice, PageHead, Tag } from "../components";
import { formatDate, formatDateTime, formatMoney, formatPercent, humanize } from "../format";
import { useAsync } from "../hooks";
import type { DocumentDetail, InvoiceDetail } from "../types";
import { typeLabel } from "./LibraryPage";

function InvoiceBlock({ invoice }: { invoice: InvoiceDetail }) {
  return (
    <section aria-labelledby="invoice-heading" className="invoice-block">
      <h2 id="invoice-heading">Invoice</h2>
      <p className="meta-line">
        <Tag value={invoice.status} tone={invoice.status === "approved" ? "good" : "warn"} />
        <span>Extraction confidence {formatPercent(invoice.confidence)}</span>
        {invoice.duplicate_of_id ? (
          <>
            <Tag value="possible duplicate" tone="warn" />
            <span>of invoice {invoice.duplicate_of_id}</span>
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
        <div className="table-scroll">
          <table className="lines">
            <caption className="visually-hidden">Line items</caption>
            <thead>
              <tr>
                <th scope="col">Line</th>
                <th scope="col">Description</th>
                <th scope="col" className="num">
                  Quantity
                </th>
                <th scope="col" className="num">
                  Unit price
                </th>
                <th scope="col" className="num">
                  Amount
                </th>
              </tr>
            </thead>
            <tbody>
              {invoice.lines.map((line) => (
                <tr key={line.position}>
                  <td>{line.position}</td>
                  <td>{line.description}</td>
                  <td className="num">{line.quantity}</td>
                  <td className="num">{line.unit_price}</td>
                  <td className="num">{line.amount}</td>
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

/** Highlights line by line, so blank lines are not marked. */
function Highlighted({ text }: { text: string }) {
  return text.split("\n").map((line, index) => (
    <Fragment key={index}>
      {index > 0 ? "\n" : ""}
      {line.trim() ? <mark>{line}</mark> : line}
    </Fragment>
  ));
}

function DocumentBody({ doc }: { doc: DocumentDetail }) {
  const { hash } = useLocation();
  // A citation links to its section. Scroll this window only: scrollIntoView would also move a
  // page that frames the app.
  useEffect(() => {
    const target = hash ? document.getElementById(hash.slice(1)) : null;
    if (target) {
      window.scrollTo(0, target.getBoundingClientRect().top + window.scrollY - 72);
    }
  }, [hash]);

  return (
    <div className="reading">
      <p className="crumbs">
        <Link to="/library">Back to the library</Link>
      </p>
      <PageHead title={doc.title} />

      {doc.injection_flagged ? (
        <Notice tone="info">
          This document contains text that looks like an instruction to the assistant. Sections
          flagged below are held back from every model; the rest is used normally.
        </Notice>
      ) : null}

      {doc.invoice ? <InvoiceBlock invoice={doc.invoice} /> : null}

      <section aria-labelledby="sections-heading">
        <h2 id="sections-heading" className="section-title">
          Text, section by section
        </h2>
        {doc.chunks.length === 0 ? <p>No text was extracted from this document.</p> : null}
        <ol className="chunks sheet">
          {doc.chunks.map((chunk) => (
            <li
              key={chunk.id}
              id={`chunk-${chunk.id}`}
              className={hash === `#chunk-${chunk.id}` ? "cited" : undefined}
            >
              <h3>
                {chunk.section_title ?? `Section ${chunk.ordinal + 1}`}{" "}
                {chunk.section_title ? <span className="muted">section {chunk.ordinal + 1}</span> : null}
                {hash === `#chunk-${chunk.id}` ? <Tag value="cited passage" tone="info" /> : null}
              </h3>
              {chunk.quarantined ? (
                <p>
                  <Tag value="held back from models" tone="bad" /> Signals:{" "}
                  {chunk.injection_signals.map(humanize).join(", ")}
                </p>
              ) : null}
              <p className="chunk-text">
                {hash === `#chunk-${chunk.id}` ? <Highlighted text={chunk.text} /> : chunk.text}
              </p>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="filing-heading">
        <h2 id="filing-heading" className="section-title">
          Filing details
        </h2>
        <dl className="facts">
          <div>
            <dt>Type</dt>
            <dd>{typeLabel(doc.doc_type)}</dd>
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
      </section>
    </div>
  );
}

export function DocumentPage() {
  const { id } = useParams();
  const documentId = Number(id);
  const valid = Number.isInteger(documentId) && documentId > 0;
  const [state, reload] = useAsync(() => api.document(documentId), [documentId]);

  if (!valid) {
    return <ErrorNotice message="That document link is not valid." />;
  }
  if (state.status === "loading") {
    return <Loading label="Loading document" />;
  }
  if (state.status === "error") {
    return <ErrorNotice message={state.message} onRetry={reload} />;
  }
  return <DocumentBody doc={state.data} />;
}
