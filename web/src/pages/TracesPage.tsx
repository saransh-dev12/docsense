import { useState, type FormEvent } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";

import { api, type TraceQuery } from "../api";
import { EmptyState, ErrorNotice, Field, Loading, PageHead, Pager, Tag, type Tone } from "../components";
import { formatDateTime, humanize } from "../format";
import { useAsync } from "../hooks";

const PAGE_SIZE = 25;
const KINDS = ["classify", "extract", "embed", "qa", "agent_tool", "agent_answer"];

const KIND_LABELS: Record<string, string> = {
  classify: "Classification",
  extract: "Extraction",
  embed: "Embedding",
  qa: "Question answering",
  agent_tool: "Agent tool choice",
  agent_answer: "Agent answer",
};

function kindLabel(kind: string): string {
  return KIND_LABELS[kind] ?? humanize(kind);
}

function outcomeLabel(outcome: string): string {
  return outcome === "ok" ? "OK" : outcome;
}

function outcomeTone(outcome: string): Tone {
  if (outcome === "answered" || outcome === "ok") {
    return "good";
  }
  if (outcome === "error" || outcome === "invalid_output") {
    return "bad";
  }
  return outcome.startsWith("refused") || outcome.endsWith("rejected") ? "warn" : "neutral";
}

export function TracesPage() {
  const [params, setParams] = useSearchParams();
  const kind = params.get("kind") ?? "";
  const outcome = params.get("outcome") ?? "";
  const offset = Math.max(0, Number(params.get("offset") ?? 0) || 0);
  const query: TraceQuery = { kind: kind || undefined, outcome: outcome || undefined, limit: PAGE_SIZE, offset };
  const [state, reload] = useAsync(() => api.traces(query), [kind, outcome, offset]);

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
      <PageHead title="Traces">
        Every model call is recorded: the model and prompt version, the tokens and cost the provider
        reported, the time it took and what happened to the answer. Question and answer text is shown
        only to a signed-in admin.
      </PageHead>

      <form className="toolbar" onSubmit={apply} aria-label="Trace filters">
        <Field id="trace-kind" label="Kind">
          <select id="trace-kind" value={draftKind} onChange={(e) => setDraftKind(e.target.value)}>
            <option value="">All kinds</option>
            {KINDS.map((value) => (
              <option key={value} value={value}>
                {kindLabel(value)}
              </option>
            ))}
          </select>
        </Field>
        <Field id="trace-outcome" label="Outcome">
          <input
            id="trace-outcome"
            value={draftOutcome}
            placeholder="answered, refused, error"
            maxLength={40}
            onChange={(e) => setDraftOutcome(e.target.value)}
          />
        </Field>
        <button type="submit">Apply filters</button>
      </form>

      {state.status === "loading" ? <Loading label="Loading traces" /> : null}
      {state.status === "error" ? <ErrorNotice message={state.message} onRetry={reload} /> : null}
      {state.status === "ready" && state.data.items.length === 0 ? (
        <EmptyState title="No traces match">
          Calls appear here as soon as a document is read or a question is asked.
        </EmptyState>
      ) : null}
      {state.status === "ready" && state.data.items.length > 0 ? (
        <div className="panel table-panel">
          <table className="stacking traces">
            <caption className="visually-hidden">Model calls, newest first</caption>
            <thead>
              <tr>
                <th scope="col">Trace</th>
                <th scope="col">When</th>
                <th scope="col">Kind</th>
                <th scope="col">Model</th>
                <th scope="col">Outcome</th>
                <th scope="col" className="num">
                  Tokens in / out
                </th>
                <th scope="col" className="num">
                  Cost
                </th>
                <th scope="col" className="num">
                  Latency
                </th>
              </tr>
            </thead>
            <tbody>
              {state.data.items.map((trace) => (
                <tr key={trace.id}>
                  <th scope="row">
                    <Link to={`/traces/${trace.id}`}>Trace {trace.id}</Link>
                  </th>
                  <td data-label="When">{formatDateTime(trace.created_at)}</td>
                  <td data-label="Kind">{kindLabel(trace.kind)}</td>
                  <td data-label="Model" title={trace.provider}>
                    <code>{trace.model}</code>
                  </td>
                  <td data-label="Outcome">
                    <Tag value={outcomeLabel(trace.outcome)} tone={outcomeTone(trace.outcome)} />
                  </td>
                  <td data-label="Tokens in / out" className="num">
                    {trace.input_tokens ?? "–"} / {trace.output_tokens ?? "–"}
                  </td>
                  <td data-label="Cost" className="num">
                    {trace.cost_credits === null ? "–" : trace.cost_credits.toFixed(6)}
                  </td>
                  <td data-label="Latency" className="num">
                    {trace.latency_ms} ms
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

export function TraceDetailPage() {
  const { id } = useParams();
  const traceId = Number(id);
  const valid = Number.isInteger(traceId) && traceId > 0;
  const [state, reload] = useAsync(() => api.trace(traceId), [traceId]);

  if (!valid) {
    return <ErrorNotice message="That trace link is not valid." />;
  }
  if (state.status === "loading") {
    return <Loading label="Loading trace" />;
  }
  if (state.status === "error") {
    return <ErrorNotice message={state.message} onRetry={reload} />;
  }
  const trace = state.data;
  return (
    <>
      <p className="crumbs">
        <Link to="/traces">Back to traces</Link>
      </p>
      <PageHead title={`Trace ${trace.id}`} />
      <dl className="panel facts">
        <div>
          <dt>Outcome</dt>
          <dd>
            <Tag value={outcomeLabel(trace.outcome)} tone={outcomeTone(trace.outcome)} />
          </dd>
        </div>
        <div>
          <dt>When</dt>
          <dd>{formatDateTime(trace.created_at)}</dd>
        </div>
        <div>
          <dt>Kind</dt>
          <dd>{kindLabel(trace.kind)}</dd>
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
        <section className="panel block">
          <h2>Question</h2>
          <p>{trace.question}</p>
        </section>
      ) : null}
      {trace.answer_preview ? (
        <section className="panel block">
          <h2>Answer preview</h2>
          <p>{trace.answer_preview}</p>
        </section>
      ) : null}
      {trace.citations.length > 0 ? (
        <section className="panel block">
          <h2>Citations</h2>
          <p>
            <code>{trace.citations.join(", ")}</code>
          </p>
        </section>
      ) : null}
      {trace.tool_calls.length > 0 ? (
        <section className="panel block">
          <h2>Tool calls</h2>
          <pre className="code">{JSON.stringify(trace.tool_calls, null, 2)}</pre>
        </section>
      ) : null}
      {trace.error_message ? (
        <section className="panel block">
          <h2>Error</h2>
          <p>{trace.error_message}</p>
        </section>
      ) : null}
      {trace.document_id ? (
        <p>
          <Link to={`/documents/${trace.document_id}`}>Open the related document</Link>
        </p>
      ) : null}
    </>
  );
}
