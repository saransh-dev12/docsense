import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { EmptyState, ErrorNotice, Field, Loading, PageHead, Pager, Tag } from "../components";
import { humanize } from "../format";
import { useAsync } from "../hooks";

const PAGE_SIZE = 20;
const DOC_TYPES = ["invoice", "menu", "policy", "sop", "other", "unknown"];

export function typeLabel(type: string): string {
  return type === "sop" ? "SOP" : humanize(type);
}

export function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const docType = params.get("type") ?? "";
  const q = params.get("q") ?? "";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);

  const [draftQ, setDraftQ] = useState(q);
  const [draftType, setDraftType] = useState(docType);
  const [state, reload] = useAsync(
    () =>
      api.documents({
        doc_type: docType || undefined,
        q: q || undefined,
        limit: PAGE_SIZE,
        offset,
      }),
    [docType, q, offset],
  );

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams();
    if (draftType) {
      next.set("type", draftType);
    }
    if (draftQ.trim()) {
      next.set("q", draftQ.trim());
    }
    setParams(next);
  }

  function goToOffset(nextOffset: number) {
    const next = new URLSearchParams(params);
    if (nextOffset > 0) {
      next.set("offset", String(nextOffset));
    } else {
      next.delete("offset");
    }
    setParams(next);
  }

  return (
    <>
      <PageHead title="Library">
        Every document the assistant can read. It is all public demo data; uploads and review actions
        need the admin token.
      </PageHead>

      <form role="search" className="toolbar" onSubmit={applyFilters}>
        <Field id="doc-q" label="Search titles and text">
          <input
            id="doc-q"
            type="search"
            value={draftQ}
            onChange={(event) => setDraftQ(event.target.value)}
            maxLength={200}
          />
        </Field>
        <Field id="doc-type" label="Document type">
          <select id="doc-type" value={draftType} onChange={(event) => setDraftType(event.target.value)}>
            <option value="">All types</option>
            {DOC_TYPES.map((type) => (
              <option key={type} value={type}>
                {typeLabel(type)}
              </option>
            ))}
          </select>
        </Field>
        <button type="submit">Apply filters</button>
      </form>

      {state.status === "loading" ? <Loading label="Loading documents" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} onRetry={reload} /> : null}
      {state.status === "ready" && state.data.items.length === 0 ? (
        <EmptyState title="No documents match these filters">
          <Link to="/library" onClick={() => (setDraftQ(""), setDraftType(""))}>
            Clear the filters
          </Link>{" "}
          to see the whole library.
        </EmptyState>
      ) : null}
      {state.status === "ready" && state.data.items.length > 0 ? (
        <div className="panel table-panel">
          <table className="stacking docs">
            <caption className="visually-hidden">Documents, one row each</caption>
            <thead>
              <tr>
                <th scope="col">Title</th>
                <th scope="col">Type</th>
                <th scope="col" className="optional">
                  Classified by
                </th>
                <th scope="col">Invoice status</th>
                <th scope="col" className="num optional">
                  Sections
                </th>
                <th scope="col">Notes</th>
              </tr>
            </thead>
            <tbody>
              {state.data.items.map((item) => (
                <tr key={item.id}>
                  <th scope="row">
                    <Link to={`/documents/${item.id}`}>{item.title}</Link>
                  </th>
                  <td data-label="Type">{typeLabel(item.doc_type)}</td>
                  <td data-label="Classified by" className="muted optional">
                    {humanize(item.classification_source)}
                  </td>
                  <td data-label="Invoice" className={item.invoice_status ? undefined : "phone-hide"}>
                    {item.invoice_status ? (
                      <Tag
                        value={item.invoice_status}
                        tone={item.invoice_status === "approved" ? "good" : "warn"}
                      />
                    ) : (
                      <span className="muted">Not an invoice</span>
                    )}
                  </td>
                  <td data-label="Sections" className="num optional">
                    {item.chunk_count}
                  </td>
                  <td data-label="Notes" className={item.injection_flagged ? undefined : "phone-hide"}>
                    {item.injection_flagged ? (
                      <Tag value="possible prompt injection" tone="bad" />
                    ) : (
                      <span className="muted">{item.is_synthetic ? "Synthetic sample" : "Uploaded"}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pager offset={offset} limit={PAGE_SIZE} total={state.data.total} onChange={goToOffset} />
        </div>
      ) : null}
    </>
  );
}
