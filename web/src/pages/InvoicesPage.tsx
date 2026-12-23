import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, type InvoiceQuery } from "../api";
import { ErrorNotice, Field, Loading, Tag } from "../components";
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
  const [state] = useAsync(() => api.invoices(query), [params.toString()]);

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
      <h1>Invoices</h1>
      <p>
        Invoice totals are grouped by currency, so amounts in different currencies are never added
        together.
      </p>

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
      {state.status === "error" ? <ErrorNotice message={state.message} /> : null}
      {state.status === "ready" ? (
        <>
          <section aria-labelledby="totals-heading">
            <h2 id="totals-heading">Totals</h2>
            {state.data.excluded_pending > 0 ? (
              <p>
                Totals leave out {state.data.excluded_pending} invoice(s) still awaiting review.
              </p>
            ) : null}
            {state.data.totals.length === 0 ? (
              <p>No invoices match these filters.</p>
            ) : (
              <div className="table-wrap">
                <table>
                  <caption className="visually-hidden">Totals by currency</caption>
                  <thead>
                    <tr>
                      <th scope="col">Currency</th>
                      <th scope="col">Invoices</th>
                      <th scope="col">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {state.data.totals.map((row) => (
                      <tr key={row.currency ?? "none"}>
                        <th scope="row">{row.currency ?? "Not stated"}</th>
                        <td>{row.count}</td>
                        <td>{formatMoney(row.total, row.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section aria-labelledby="rows-heading">
            <h2 id="rows-heading">Invoices</h2>
            {state.data.items.length === 0 ? null : (
              <div className="table-wrap">
                <table>
                  <caption className="visually-hidden">Invoices matching the filters</caption>
                  <thead>
                    <tr>
                      <th scope="col">Invoice number</th>
                      <th scope="col">Vendor</th>
                      <th scope="col">Date</th>
                      <th scope="col">Due</th>
                      <th scope="col">Total</th>
                      <th scope="col">Status</th>
                      <th scope="col">Document</th>
                    </tr>
                  </thead>
                  <tbody>
                    {state.data.items.map((invoice) => (
                      <tr key={invoice.id}>
                        <td>{invoice.invoice_number ?? "Not stated"}</td>
                        <td>{invoice.vendor_name ?? "Not stated"}</td>
                        <td>{formatDate(invoice.invoice_date)}</td>
                        <td>{formatDate(invoice.due_date)}</td>
                        <td>{formatMoney(invoice.total, invoice.currency)}</td>
                        <td>
                          <Tag value={invoice.status} tone={invoice.status === "approved" ? "good" : "warn"} />
                        </td>
                        <td>
                          <Link to={`/documents/${invoice.document_id}`}>Open document</Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      ) : null}
    </>
  );
}
