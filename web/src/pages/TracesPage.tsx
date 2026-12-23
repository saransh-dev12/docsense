import { useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, type TraceQuery } from "../api";
import { ErrorNotice, Field, Loading, Pager, Tag } from "../components";
import { formatDateTime, humanize } from "../format";
import { useAsync } from "../hooks";

const PAGE_SIZE = 25;
const KINDS = ["classify", "extract", "embed", "qa", "agent_tool", "agent_answer"];

export function TracesPage() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") ?? "";
  const outcome = params.get("outcome") ?? "";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);
  const query: TraceQuery = { kind: kind || undefined, outcome: outcome || undefined, limit: PAGE_SIZE, offset };
  const [state] = useAsync(() => api.traces(query), [kind, outcome, offset]);

  const [draftKind, setDraftKind] = useState(kind);
  const [draftOutcome, setDraftOutcome] = useState(outcome);

  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const next = new URLSearchParams();
    if (draftKind) {
      next.set("kind", draftKind);
    }
    if (draftOutcome.trim()) {
      next.set("outcome", draftOutcome.trim());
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
      <h1>Traces</h1>
      <p>Question, answer and tool-argument text is shown only when signed in as admin.</p>
      <p>
        Every call to a model is recorded: which model and prompt version ran, the tokens and cost
        reported by the provider, how long it took, and what the system did with the answer.
      </p>

      <form className="toolbar" onSubmit={apply} aria-label="Trace filters">
        <Field id="trace-kind" label="Kind">
          <select id="trace-kind" value={draftKind} onChange={(e) => setDraftKind(e.target.value)}>
            <option value="">All kinds</option>
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="trace-outcome" label="Outcome" hint="For example answered, refused or error">
          <input
            id="trace-outcome"
            value={draftOutcome}
            maxLength={40}
            onChange={(e) => setDraftOutcome(e.target.value)}
          />
        </Field>
        <button type="submit">Apply filters</button>
      </form>

      {state.status === "loading" ? <Loading label="Loading traces" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} /> : null}
      {state.status === "ready" ? (
        <>
          <p className="status-line">{state.data.total} traces</p>
          <div className="table-wrap">
            <table>
              <caption className="visually-hidden">Model calls, newest first</caption>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Model</th>
                  <th scope="col">Outcome</th>
                  <th scope="col">Tokens in / out</th>
                  <th scope="col">Cost</th>
                  <th scope="col">Latency</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {state.data.items.map((trace) => (
                  <tr key={trace.id}>
                    <td>{formatDateTime(trace.created_at)}</td>
                    <td>{humanize(trace.kind)}</td>
                    <td>
                      {trace.provider} / <code>{trace.model}</code>
                    </td>
                    <td>{humanize(trace.outcome)}</td>
                    <td>
                      {trace.input_tokens ?? "–"} / {trace.output_tokens ?? "–"}
                    </td>
                    <td>{trace.cost_credits === null ? "–" : trace.cost_credits.toFixed(6)}</td>
                    <td>{trace.latency_ms} ms</td>
                    <td>
                      <Link to={`/traces/${trace.id}`}>Trace {trace.id}</Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager offset={offset} limit={PAGE_SIZE} total={state.data.total} onChange={goToOffset} />
        </>
      ) : null}
    </>
  );
}

export function TraceDetailPage() {
  const { id } = useParams();
  const traceId = Number(id);
  const valid = Number.isInteger(traceId) && traceId > 0;
  const [state] = useAsync(() => api.trace(traceId), [traceId]);

  if (!valid) {
    return <ErrorNotice message="That trace link is not valid." />;
  }
  if (state.status === "loading") {
    return <Loading label="Loading trace" />;
  }
  if (state.status === "error") {
    return <ErrorNotice message={state.message} />;
  }
  const trace = state.data;
  return (
    <>
      <h1>Trace {trace.id}</h1>
      <p>
        <Link to="/traces">Back to traces</Link>
      </p>
      <dl className="facts">
        <div>
          <dt>Outcome</dt>
          <dd>
            <Tag value={trace.outcome} tone={trace.outcome === "error" ? "warn" : "neutral"} />
          </dd>
        </div>
        <div>
          <dt>When</dt>
          <dd>{formatDateTime(trace.created_at)}</dd>
        </div>
        <div>
          <dt>Kind</dt>
          <dd>{humanize(trace.kind)}</dd>
        </div>
        <div>
          <dt>Provider and model</dt>
          <dd>
            {trace.provider} / <code>{trace.model}</code>
          </dd>
        </div>
        <div>
          <dt>Prompt version</dt>
          <dd>
            <code>{trace.prompt_version}</code>
          </dd>
        </div>
        <div>
          <dt>Tokens in / out</dt>
          <dd>
            {trace.input_tokens ?? "not reported"} / {trace.output_tokens ?? "not reported"}
          </dd>
        </div>
        <div>
          <dt>Cost (provider-reported)</dt>
          <dd>{trace.cost_credits === null ? "not reported" : trace.cost_credits.toFixed(6)}</dd>
        </div>
        <div>
          <dt>Latency</dt>
          <dd>{trace.latency_ms} ms</dd>
        </div>
      </dl>
      {trace.question ? (
        <section className="block">
          <h2>Question</h2>
          <p>{trace.question}</p>
        </section>
      ) : null}
      {trace.answer_preview ? (
        <section className="block">
          <h2>Answer preview</h2>
          <p>{trace.answer_preview}</p>
        </section>
      ) : null}
      {trace.citations.length > 0 ? (
        <section className="block">
          <h2>Citations</h2>
          <p>{trace.citations.join(", ")}</p>
        </section>
      ) : null}
      {trace.tool_calls.length > 0 ? (
        <section className="block">
          <h2>Tool calls</h2>
          <pre className="code">{JSON.stringify(trace.tool_calls, null, 2)}</pre>
        </section>
      ) : null}
      {trace.error_message ? (
        <section className="block">
          <h2>Error</h2>
          <p>{trace.error_message}</p>
        </section>
      ) : null}
      {trace.document_id ? (
        <p>
          Related document: <Link to={`/documents/${trace.document_id}`}>open</Link>
        </p>
      ) : null}
    </>
  );
}
