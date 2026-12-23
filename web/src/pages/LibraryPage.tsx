import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api } from "../api";
import { ErrorNotice, Field, Loading, Pager, Tag } from "../components";
import { humanize } from "../format";
import { useAsync } from "../hooks";

const PAGE_SIZE = 20;
const DOC_TYPES = ["invoice", "menu", "policy", "sop", "other", "unknown"];

export function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const docType = params.get("type") ?? "";
  const q = params.get("q") ?? "";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);

  const [draftQ, setDraftQ] = useState(q);
  const [draftType, setDraftType] = useState(docType);
  const [state] = useAsync(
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
      <h1>Library</h1>
      <p>
        Browse the documents the assistant can read. Everything here is public demo data; uploads
        and review actions need the admin token.
      </p>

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
                {humanize(type)}
              </option>
            ))}
          </select>
        </Field>
        <button type="submit">Apply filters</button>
      </form>

      {state.status === "loading" ? <Loading label="Loading documents" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} /> : null}
      {state.status === "ready" ? (
        <>
          <p className="status-line">{state.data.total} documents match</p>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">Documents, one row each</caption>
              <thead>
                <tr>
                  <th scope="col">Title</th>
                  <th scope="col">Type</th>
                  <th scope="col">Classified by</th>
                  <th scope="col">Invoice</th>
                  <th scope="col">Sections</th>
                  <th scope="col">Flags</th>
                </tr>
              </thead>
              <tbody>
                {state.data.items.map((item) => (
                  <tr key={item.id}>
                    <th scope="row">
                      <Link to={`/documents/${item.id}`}>{item.title}</Link>
                    </th>
                    <td>{humanize(item.doc_type)}</td>
                    <td>{humanize(item.classification_source)}</td>
                    <td>{item.invoice_status ? <Tag value={item.invoice_status} tone={item.invoice_status === "approved" ? "good" : "warn"} /> : "Not an invoice"}</td>
                    <td>{item.chunk_count}</td>
                    <td>
                      {item.injection_flagged ? <Tag value="possible prompt injection" tone="warn" /> : null}
                      {item.is_synthetic ? <Tag value="synthetic sample" /> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {state.data.items.length === 0 ? <p>No documents match these filters.</p> : null}
          <Pager
            offset={offset}
            limit={PAGE_SIZE}
            total={state.data.total}
            onChange={goToOffset}
          />
        </>
      ) : null}
    </>
  );
}
