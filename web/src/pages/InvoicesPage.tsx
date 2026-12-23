import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, type InvoiceQuery } from "../api";
import { EmptyState, ErrorNotice, Field, Loading, PageHead, Tag } from "../components";
import { formatDate, formatMoney } from "../format";
import { useAsync } from "../hooks";

const ROW_LIMITS = [10, 20];

function queryFrom(params: URLSearchParams): InvoiceQuery {
  const limit = Number(params.get("limit") ?? 10);
  return {
    vendor: params.get("vendor") || undefined,
    status: params.get("status") || undefined,
    currency: params.get("currency") || undefined,
    min_total: params.get("min_total") || undefined,
    max_total: params.get("max_total") || undefined,
    limit: ROW_LIMITS.includes(limit) ? limit : 10,
  };
}

export function InvoicesPage() {
  const [params, setParams] = useSearchParams();
  const query = queryFrom(params);
  const [state, reload] = useAsync(() => api.invoices(query), [params.toString()]);

  const [vendor, setVendor] = useState(query.vendor ?? "");
  const [status, setStatus] = useState(query.status ?? "");
  const [currency, setCurrency] = useState(query.currency ?? "");
  const [minTotal, setMinTotal] = useState(query.min_total ?? "");
  const [maxTotal, setMaxTotal] = useState(query.max_total ?? "");
  const [limit, setLimit] = useState(String(query.limit ?? 10));

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams();
    const pairs: [string, string][] = [
      ["vendor", vendor.trim()],
      ["status", status],
      ["currency", currency.trim().toUpperCase()],
      ["min_total", minTotal.trim()],
      ["max_total", maxTotal.trim()],
      ["limit", limit],
    ];
    for (const [key, value] of pairs) {
      if (value) {
        next.set(key, value);
      }
    }
    setParams(next);
  }

  return (
    <>
      <PageHead title="Invoices">
        Extracted from the supplier invoices in the library and checked against their own arithmetic.
        Totals are grouped by currency, so different currencies are never added together.
      </PageHead>

      <form className="toolbar" onSubmit={apply} aria-label="Invoice filters">
        <Field id="inv-vendor" label="Vendor contains">
          <input id="inv-vendor" value={vendor} maxLength={100} onChange={(e) => setVendor(e.target.value)} />
        </Field>
        <Field id="inv-status" label="Status">
          <select id="inv-status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Any</option>
            <option value="approved">Approved</option>
            <option value="pending_review">Pending review</option>
          </select>
        </Field>
        <Field id="inv-currency" label="Currency code">
          <input
            id="inv-currency"
            value={currency}
            maxLength={3}
            placeholder="USD"
            onChange={(e) => setCurrency(e.target.value)}
          />
        </Field>
        <Field id="inv-min" label="Minimum total">
          <input id="inv-min" inputMode="decimal" value={minTotal} onChange={(e) => setMinTotal(e.target.value)} />
        </Field>
        <Field id="inv-max" label="Maximum total">
          <input id="inv-max" inputMode="decimal" value={maxTotal} onChange={(e) => setMaxTotal(e.target.value)} />
        </Field>
        <Field id="inv-limit" label="Rows">
          <select id="inv-limit" value={limit} onChange={(e) => setLimit(e.target.value)}>
            {ROW_LIMITS.map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </Field>
        <button type="submit">Apply filters</button>
      </form>

      {state.status === "loading" ? <Loading label="Loading invoices" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} onRetry={reload} /> : null}
      {state.status === "ready" ? (
        <>
          <section aria-labelledby="totals-heading" className="panel totals">
            <h2 id="totals-heading" className="visually-hidden">
              Totals
            </h2>
            {state.data.totals.length === 0 ? (
              <div>
                <p className="total-label">Approved total</p>
                <p className="total-value muted">None</p>
                <p className="total-note">No approved invoices match these filters.</p>
              </div>
            ) : (
              state.data.totals.map((row) => (
                <div key={row.currency ?? "none"}>
                  <p className="total-label">Approved in {row.currency ?? "no stated currency"}</p>
                  <p className="total-value">{formatMoney(row.total, row.currency)}</p>
                  <p className="total-note">
                    {row.count} {row.count === 1 ? "invoice" : "invoices"}
                  </p>
                </div>
              ))
            )}
            {state.data.excluded_pending > 0 ? (
              <div>
                <p className="total-label">Awaiting review</p>
                <p className="total-value">{state.data.excluded_pending}</p>
                <p className="total-note">
                  Left out of the totals. <Link to="/review">Open the review queue</Link>
                </p>
              </div>
            ) : null}
          </section>

          <section aria-labelledby="rows-heading">
            <h2 id="rows-heading" className="visually-hidden">
              Invoice rows
            </h2>
            {state.data.items.length === 0 ? (
              <EmptyState title="No invoices match these filters">
                Loosen a filter and apply again.
              </EmptyState>
            ) : (
              <div className="panel table-panel">
                <table className="stacking invoices">
                  <caption className="visually-hidden">Invoices matching the filters</caption>
                  <thead>
                    <tr>
                      <th scope="col">Invoice number</th>
                      <th scope="col">Vendor</th>
                      <th scope="col">Date</th>
                      <th scope="col">Due</th>
                      <th scope="col" className="num">
                        Total
                      </th>
                      <th scope="col">Status</th>
                      <th scope="col">Document</th>
                    </tr>
                  </thead>
                  <tbody>
                    {state.data.items.map((invoice) => (
                      <tr key={invoice.id}>
                        <th scope="row">
                          <code>{invoice.invoice_number ?? "Not stated"}</code>
                        </th>
                        <td data-label="Vendor">{invoice.vendor_name ?? "Not stated"}</td>
                        <td data-label="Date">{formatDate(invoice.invoice_date)}</td>
                        <td data-label="Due" className={invoice.due_date ? undefined : "muted"}>
                          {formatDate(invoice.due_date)}
                        </td>
                        <td data-label="Total" className="num">
                          {formatMoney(invoice.total, invoice.currency)}
                        </td>
                        <td data-label="Status">
                          <Tag
                            value={invoice.status}
                            tone={invoice.status === "approved" ? "good" : "warn"}
                          />
                        </td>
                        <td data-label="Document">
                          <Link
                            to={`/documents/${invoice.document_id}`}
                            aria-label={`Open document for invoice ${invoice.invoice_number ?? invoice.id}`}
                          >
                            Open
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="table-foot">
                  Showing {state.data.items.length} {state.data.items.length === 1 ? "invoice" : "invoices"}
                  {state.data.items.length === query.limit ? ", the row limit set above" : ""}
                </p>
              </div>
            )}
          </section>
        </>
      ) : null}
    </>
  );
}
