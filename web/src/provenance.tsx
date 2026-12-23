import { Link } from "react-router-dom";

import { api } from "./api";
import { humanize } from "./format";
import { useAsync } from "./hooks";
import type { AgentResponse, AnswerResponse, TraceView } from "./types";

/**
 * How one answer was produced, built only from the answer and its public trace rows. The API does
 * not return retrieval ranks or scores, so none are shown.
 */

type State = "done" | "stopped" | "skipped" | "pending";
interface Stage {
  label: string;
  value: string;
  detail?: string;
  state: State;
}

const STEP_LABELS: Record<string, string> = {
  embed: "Embed the question",
  qa: "Answer from passages",
  agent_tool: "Choose a tool",
  agent_answer: "Answer from tool results",
};

/** A record of a request that ended without calling a model. */
const isLocal = (trace: TraceView) => trace.model === "none";

const count = (value: number, noun: string) => `${value} ${noun}${value === 1 ? "" : "s"}`;
const number = (value: number) => value.toLocaleString("en-US");
const tokensOf = (trace: TraceView) => (trace.input_tokens ?? 0) + (trace.output_tokens ?? 0);
const hasTokens = (trace: TraceView) => trace.input_tokens !== null || trace.output_tokens !== null;

function callFigures(traces: TraceView[]): string {
  const parts = [`${number(traces.reduce((sum, t) => sum + t.latency_ms, 0))} ms`];
  if (traces.some(hasTokens)) {
    parts.push(`${number(traces.reduce((sum, t) => sum + tokensOf(t), 0))} tokens`);
  }
  return parts.join(" · ");
}

function citationStage(
  response: AnswerResponse,
  last: TraceView | undefined,
  unread: string | null,
): Stage {
  const label = "Citation check";
  const dropped = response.dropped_citation_ids.length;
  if (response.status === "answered") {
    return {
      label,
      value: `${count(response.citations.length, "citation")} verified`,
      detail: dropped > 0 ? `${dropped} not in the evidence, removed` : "all match the evidence",
      state: "done",
    };
  }
  if (unread) {
    return { label, value: unread, state: "pending" };
  }
  if (last?.outcome === "citation_rejected") {
    return { label, value: "Failed", detail: "answer withheld", state: "stopped" };
  }
  return { label, value: "Not reached", detail: "nothing to check", state: "skipped" };
}

/** `unread` says why there are no trace rows yet, so that no stage claims a result without one. */
function stagesFor(
  response: AnswerResponse | AgentResponse,
  traces: TraceView[] | null,
  unread: string | null,
): Stage[] {
  const agent = "steps" in response;
  const embed = traces?.find((t) => t.kind === "embed");
  const last = traces?.find((t) => t.kind === (agent ? "agent_answer" : "qa"));
  const stopped = last?.outcome === "refused_no_evidence";
  const waiting = unread !== null;

  const gate: Stage = {
    label: "Refusal gate",
    value: unread ?? (stopped ? "Stopped" : "Passed"),
    detail: waiting ? undefined : stopped ? "no answer call made" : "evidence found",
    state: waiting ? "pending" : stopped ? "stopped" : "done",
  };

  const writing: Stage = {
    label: "Answer model",
    value: unread ?? (!last || isLocal(last) ? "Not called" : callFigures([last])),
    detail:
      !last || isLocal(last)
        ? undefined
        : last.outcome === "refused"
          ? "found no answer there"
          : last.model,
    state: waiting
      ? "pending"
      : !last || isLocal(last)
        ? "skipped"
        : last.outcome === "refused"
          ? "stopped"
          : "done",
  };

  let first: Stage[];
  if (agent) {
    const turns = traces?.filter((t) => t.kind === "agent_tool") ?? [];
    const tools = [...new Set(response.steps.map((step) => step.tool))];
    first = [
      {
        label: "Tool choice",
        value: unread ?? count(turns.length, "model turn"),
        detail: waiting ? undefined : callFigures(turns),
        state: waiting ? "pending" : "done",
      },
      {
        label: "Tools run",
        value: count(response.steps.length, "call"),
        detail: tools.join(", ") || "none requested",
        state: response.steps.some((step) => !step.ok) || tools.length === 0 ? "stopped" : "done",
      },
    ];
  } else {
    first = [
      {
        label: "Embed question",
        value: unread ?? (embed ? callFigures([embed]) : "Not recorded"),
        detail: embed?.model,
        state: waiting ? "pending" : "done",
      },
      { label: "Hybrid search", value: "Vector + text", detail: "rank fusion", state: "done" },
    ];
  }

  return [...first, gate, writing, citationStage(response, last, unread)];
}

function TraceTable({ traces }: { traces: TraceView[] }) {
  return (
    <table className="ledger stacking">
      <caption className="visually-hidden">Trace rows for this answer, in order</caption>
      <thead>
        <tr>
          <th scope="col">Trace</th>
          <th scope="col">Step</th>
          <th scope="col">Model and prompt</th>
          <th scope="col" className="num">
            Tokens in / out
          </th>
          <th scope="col" className="num">
            Time
          </th>
          <th scope="col">Outcome</th>
        </tr>
      </thead>
      <tbody>
        {traces.map((trace) => (
          <tr key={trace.id}>
            <th scope="row">
              <Link to={`/traces/${trace.id}`} aria-label={`trace ${trace.id}`}>
                #{trace.id}
              </Link>
            </th>
            <td data-label="Step">{STEP_LABELS[trace.kind] ?? humanize(trace.kind)}</td>
            <td data-label="Model and prompt">
              <span>
                <code>{isLocal(trace) ? "no model call" : trace.model}</code>{" "}
                <code className="muted">{trace.prompt_version}</code>
              </span>
            </td>
            <td data-label="Tokens in / out" className="num">
              {trace.input_tokens ?? "–"} / {trace.output_tokens ?? "–"}
            </td>
            <td data-label="Time" className="num">
              {number(trace.latency_ms)} ms
            </td>
            <td data-label="Outcome">{trace.outcome === "ok" ? "OK" : humanize(trace.outcome)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Provenance({ response }: { response: AnswerResponse | AgentResponse }) {
  const [state, reload] = useAsync(
    () => Promise.all(response.trace_ids.map((id) => api.trace(id))),
    [response.trace_ids.join(",")],
  );
  const traces = state.status === "ready" ? state.data : null;
  const calls = traces?.filter((trace) => !isLocal(trace)) ?? [];
  const costs = calls.flatMap((trace) => (trace.cost_credits === null ? [] : [trace.cost_credits]));
  const steps = "steps" in response ? response.steps : [];
  const unread = traces ? null : state.status === "error" ? "Unavailable" : "Reading trace";
  const stages = stagesFor(response, traces, unread);

  return (
    <section className="provenance" aria-labelledby="how-heading">
      <h3 id="how-heading">How this answer was produced</h3>
      <ol className="stages">
        {stages.map((stage) => (
          <li key={stage.label} className={`stage stage-${stage.state}`}>
            <span className="stage-label">{stage.label}</span>
            <strong>{stage.value}</strong>
            {stage.detail ? <span className="stage-detail">{stage.detail}</span> : null}
          </li>
        ))}
      </ol>
      {state.status === "error" ? (
        <p className="ledger-note" role="alert">
          The trace could not be loaded, so some stages are incomplete. {state.message}{" "}
          <button type="button" className="button-link" onClick={reload}>
            Retry
          </button>
        </p>
      ) : null}
      {traces ? (
        <details>
          <summary>
            Full trace
            <span>
              {count(calls.length, "model call")} · {callFigures(calls)}
              {costs.length > 0
                ? ` · ${costs.reduce((sum, cost) => sum + cost, 0).toFixed(6)} credits`
                : ""}
            </span>
          </summary>
          <TraceTable traces={traces} />
          {steps.length > 0 ? (
            <ol className="tool-calls" aria-label="Tool calls">
              {steps.map((step, index) => (
                <li key={`${step.tool}-${index}`}>
                  <code>
                    {step.tool}({JSON.stringify(step.args)})
                  </code>
                  <span>
                    {step.ok
                      ? `returned ${step.evidence_ids.join(", ") || "nothing citable"}`
                      : `failed: ${step.error ?? "unknown error"}`}
                  </span>
                </li>
              ))}
            </ol>
          ) : null}
          {response.dropped_citation_ids.length > 0 ? (
            <p className="ledger-note">
              Removed citation ids: <code>{response.dropped_citation_ids.join(", ")}</code>
            </p>
          ) : null}
        </details>
      ) : null}
    </section>
  );
}
