import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { Field, Notice, Tag } from "../components";
import { messageOf } from "../hooks";
import type { AgentResponse, AnswerResponse, CitationView } from "../types";

type Mode = "documents" | "agent";

const KIND_LABEL: Record<CitationView["kind"], string> = {
  chunk: "Document text",
  invoice: "Invoice table",
  query: "Invoice query totals",
};

function CitationItem({ citation }: { citation: CitationView }) {
  const title = citation.document_title ?? KIND_LABEL[citation.kind];
  return (
    <li className="citation">
      <p>
        {citation.document_id ? (
          <Link to={`/documents/${citation.document_id}`}>{title}</Link>
        ) : (
          <strong>{title}</strong>
        )}
        {citation.section_title ? <span className="muted"> · {citation.section_title}</span> : null}
        <span className="muted"> · {citation.id}</span>
      </p>
      <blockquote>{citation.snippet}</blockquote>
    </li>
  );
}

function AgentSteps({ response }: { response: AgentResponse }) {
  if (response.steps.length === 0) {
    return <p>The agent did not call any tool.</p>;
  }
  return (
    <section aria-labelledby="steps-heading" className="block">
      <h3 id="steps-heading">Tool calls</h3>
      <ol>
        {response.steps.map((step, index) => (
          <li key={`${step.tool}-${index}`}>
            <code>{step.tool}</code> with <code>{JSON.stringify(step.args)}</code>:{" "}
            {step.ok ? "succeeded" : `failed (${step.error ?? "unknown error"})`}
          </li>
        ))}
      </ol>
    </section>
  );
}

function ResultView({ result, mode }: { result: AnswerResponse | AgentResponse; mode: Mode }) {
  const answered = result.status === "answered";
  return (
    <section aria-labelledby="answer-heading" className="block result">
      <h2 id="answer-heading">Answer</h2>
      <p>
        <Tag value={answered ? "answered" : "refused"} tone={answered ? "good" : "warn"} />
      </p>
      {answered ? (
        <p className="answer-text">{result.answer}</p>
      ) : (
        <p>{result.refusal_reason ?? "The documents do not answer this question."}</p>
      )}
      {result.dropped_citation_ids.length > 0 ? (
        <Notice tone="info">
          {result.dropped_citation_ids.length} citation(s) from the model were not in the retrieved
          evidence and were removed.
        </Notice>
      ) : null}
      {result.citations.length > 0 ? (
        <section aria-labelledby="citations-heading">
          <h3 id="citations-heading">Sources</h3>
          <ul className="citations">
            {result.citations.map((citation) => (
              <CitationItem key={citation.id} citation={citation} />
            ))}
          </ul>
        </section>
      ) : null}
      {mode === "agent" && "steps" in result ? <AgentSteps response={result} /> : null}
      {result.trace_ids.length > 0 ? (
        <p className="muted">
          Recorded in{" "}
          {result.trace_ids.map((traceId, index) => (
            <span key={traceId}>
              {index > 0 ? ", " : ""}
              <Link to={`/traces/${traceId}`}>trace {traceId}</Link>
            </span>
          ))}
          .
        </p>
      ) : null}
    </section>
  );
}

export function AskPage() {
  const [mode, setMode] = useState<Mode>("documents");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<{ response: AnswerResponse | AgentResponse; mode: Mode } | null>(
    null,
  );

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = question.trim();
    if (trimmed.length < 3) {
      setError("Enter a question of at least three characters.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = mode === "agent" ? await api.agent(trimmed) : await api.ask(trimmed);
      setResult({ response, mode });
    } catch (caught) {
      setResult(null);
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Ask</h1>
      <p>
        Questions are answered only from retrieved text, and each claim cites the text it came from. If
        the documents do not contain the answer, the assistant says so.
      </p>

      <form onSubmit={submit} className="stack">
        <fieldset className="choice">
          <legend>How to answer</legend>
          <label className="radio">
            <input
              type="radio"
              name="mode"
              value="documents"
              checked={mode === "documents"}
              onChange={() => setMode("documents")}
            />
            Documents only
          </label>
          <label className="radio">
            <input
              type="radio"
              name="mode"
              value="agent"
              checked={mode === "agent"}
              onChange={() => setMode("agent")}
            />
            Agent: may also total invoices from the invoice table
          </label>
        </fieldset>

        <Field id="question" label="Question">
          <textarea
            id="question"
            rows={3}
            maxLength={500}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            aria-describedby="question-hint"
          />
        </Field>
        <p className="hint" id="question-hint">
          Up to 500 characters. Example: How much is the grilled halloumi main?
        </p>
        <div>
          <button type="submit" disabled={busy}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
      </form>

      <div aria-live="polite">
        {error ? <Notice tone="error">{error}</Notice> : null}
        {result ? <ResultView result={result.response} mode={result.mode} /> : null}
      </div>
      {mode === "agent" ? (
        <p className="muted">
          The agent chooses between searching the text and querying invoice totals. It never writes its
          own SQL.
        </p>
      ) : null}
    </>
  );
}

