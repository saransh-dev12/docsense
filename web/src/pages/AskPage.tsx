import { useState, type FormEvent, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { Loading, Notice } from "../components";
import { messageOf, useAsync } from "../hooks";
import { Provenance } from "../provenance";
import type { AgentResponse, AnswerResponse, CitationView } from "../types";

type Mode = "documents" | "agent";
type Answered = { question: string; mode: Mode; response: AnswerResponse | AgentResponse };

const KIND_LABEL: Record<CitationView["kind"], string> = {
  chunk: "Document text",
  invoice: "Invoice table",
  query: "Invoice query totals",
};

const EXAMPLES: { question: string; mode: Mode; note?: string }[] = [
  { question: "How much is the grilled halloumi main?", mode: "documents" },
  { question: "What temperature must chilled goods arrive at?", mode: "documents" },
  { question: "How do we handle nut-free orders?", mode: "documents" },
  {
    question: "What did we spend with Harbor Produce Co?",
    mode: "agent",
    note: "invoice totals",
  },
  { question: "What is the capital of France?", mode: "documents", note: "not in the documents" },
];

const SAMPLE_BANNER = /^SYNTHETIC SAMPLE DATA: fictional business, not a real document\.\s*/;
const FIGURE = /(\d+(?:[.,-]\d+)*)/;
// The API cuts a snippet at this length (qa/evidence.py).
const SNIPPET_LIMIT = 400;

// Kept in memory only, so that opening a source and coming back does not lose the answer
// (and does not spend another model call asking again).
let lastAnswer: Answered | null = null;

/** The cited passage, highlighted, starting near the first figure the answer also states. */
function Excerpt({ snippet, answer }: { snippet: string; answer: string }) {
  const text = snippet.replace(SAMPLE_BANNER, "");
  const figures = new Set(answer.split(FIGURE).filter((_, index) => index % 2 === 1));
  const parts = text.split(FIGURE);

  let firstMatch = -1;
  let position = 0;
  for (let index = 0; index < parts.length; index += 1) {
    const part = parts[index] ?? "";
    if (index % 2 === 1 && figures.has(part)) {
      firstMatch = position;
      break;
    }
    position += part.length;
  }
  const start = firstMatch > 120 ? text.indexOf(" ", firstMatch - 80) + 1 : 0;
  const shown = text.slice(start).split(FIGURE);

  return (
    <blockquote>
      <mark>
        {start > 0 ? "… " : ""}
        {shown.map((part, index) =>
          index % 2 === 1 && figures.has(part) ? <strong key={index}>{part}</strong> : part,
        )}
        {snippet.length >= SNIPPET_LIMIT ? " …" : ""}
      </mark>
    </blockquote>
  );
}

function Source({
  citation,
  number,
  answer,
}: {
  citation: CitationView;
  number: number;
  answer: string;
}) {
  const title = citation.document_title ?? KIND_LABEL[citation.kind];
  const chunk = citation.kind === "chunk" ? citation.id.split(":")[1] : undefined;
  const href = citation.document_id
    ? `/documents/${citation.document_id}${chunk ? `#chunk-${chunk}` : ""}`
    : null;
  return (
    <li className="source">
      <span className="source-number" aria-hidden="true">
        {number}
      </span>
      <p className="source-title">
        {href ? <Link to={href}>{title}</Link> : <strong>{title}</strong>}
        {citation.section_title ? <span>{citation.section_title}</span> : null}
      </p>
      <Excerpt snippet={citation.snippet} answer={answer} />
      <p className="source-meta">
        <span>{KIND_LABEL[citation.kind]}</span>
        <code>{citation.id}</code>
        {href ? (
          <Link to={href} aria-label={`Open source ${number}: ${title}`}>
            Open source
          </Link>
        ) : null}
      </p>
    </li>
  );
}

function ResultView({ result, draft }: { result: Answered; draft: string }) {
  const { response, question } = result;
  const answered = response.status === "answered";
  const sources = response.citations.length;
  return (
    <section aria-labelledby="answer-heading" className="result">
      <h2 id="answer-heading" className={answered ? "verdict" : "verdict verdict-refused"}>
        {answered ? `Answered from ${sources} ${sources === 1 ? "source" : "sources"}` : "Not answered"}
      </h2>
      {draft.trim() === question ? null : <p className="answer-question">{question}</p>}
      {answered ? (
        <p className="answer-text">
          {response.answer}
          {response.citations.map((citation, index) => (
            <sup key={citation.id} className="ref">
              <span className="visually-hidden">Source </span>
              {index + 1}
            </sup>
          ))}
        </p>
      ) : (
        <>
          <p className="answer-text">
            {response.refusal_reason ?? "The documents do not answer this question."}
          </p>
          <p className="muted">
            DocSense does not guess from general knowledge.{" "}
            <Link to="/library">See what is in the library</Link>.
          </p>
        </>
      )}

      {response.citations.length > 0 ? (
        <section aria-labelledby="citations-heading">
          <h3 id="citations-heading" className="visually-hidden">
            Sources
          </h3>
          <ol className="sources">
            {response.citations.map((citation, index) => (
              <Source
                key={citation.id}
                citation={citation}
                number={index + 1}
                answer={response.answer ?? ""}
              />
            ))}
          </ol>
        </section>
      ) : null}

      <Provenance response={response} />
    </section>
  );
}

export function AskPage() {
  const [mode, setMode] = useState<Mode>(lastAnswer?.mode ?? "documents");
  const [question, setQuestion] = useState(lastAnswer?.question ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Answered | null>(lastAnswer);
  const [documents] = useAsync(() => api.documents({ limit: 1 }), []);

  async function ask(text: string, askMode: Mode) {
    const trimmed = text.trim();
    if (trimmed.length < 3) {
      setError("Enter a question of at least three characters.");
      return;
    }
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const response = askMode === "agent" ? await api.agent(trimmed) : await api.ask(trimmed);
      lastAnswer = { question: trimmed, mode: askMode, response };
      setResult(lastAnswer);
    } catch (caught) {
      lastAnswer = null;
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy) {
      void ask(question, mode);
    }
  }

  function submitOnEnter(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  const working = result !== null || busy;
  const examples = (
    <div className="examples">
      <p id="examples-label">{result || busy ? "Ask another" : "Try one"}</p>
      <ul aria-labelledby="examples-label">
        {EXAMPLES.map((example) => (
          <li key={example.question}>
            <button
              type="button"
              className="chip"
              disabled={busy}
              onClick={() => {
                setQuestion(example.question);
                setMode(example.mode);
                void ask(example.question, example.mode);
              }}
            >
              {example.question}
              {example.note ? <span>{example.note}</span> : null}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );

  return (
    <div className={working ? "ask has-result" : "ask"}>
      <header className="ask-head">
        <h1>Ask the back office.</h1>
        <p className="lede">
          {documents.status === "ready" ? (
            <Link to="/library">{documents.data.total} restaurant documents</Link>
          ) : (
            <Link to="/library">Restaurant documents</Link>
          )}
          . Every answer shows the passage it came from, or says there is none.
        </p>
      </header>

      <form onSubmit={submit} className="composer">
        <label htmlFor="question" className="visually-hidden">
          Question
        </label>
        <textarea
          id="question"
          rows={working ? 1 : 2}
          maxLength={500}
          value={question}
          placeholder="Ask about a price, a procedure or a supplier"
          onChange={(event) => setQuestion(event.target.value)}
          onKeyDown={submitOnEnter}
          aria-describedby={mode === "agent" || question.length >= 400 ? "question-hint" : undefined}
        />
        <div className="composer-bar">
          <fieldset className="mode-switch">
            <legend className="visually-hidden">How to answer</legend>
            <label>
              <input
                type="radio"
                name="mode"
                value="documents"
                checked={mode === "documents"}
                onChange={() => setMode("documents")}
              />
              <span>Documents</span>
            </label>
            <label>
              <input
                type="radio"
                name="mode"
                value="agent"
                checked={mode === "agent"}
                onChange={() => setMode("agent")}
              />
              <span>Agent with invoice totals</span>
            </label>
          </fieldset>
          <button type="submit" className="button-primary" disabled={busy}>
            {busy ? "Asking…" : "Ask"}
          </button>
        </div>
        {question.length >= 400 ? (
          <p className="hint" id="question-hint">
            {question.length} of 500 characters
          </p>
        ) : mode === "agent" ? (
          <p className="hint" id="question-hint">
            The agent picks document search or a fixed invoice query. It never writes SQL.
          </p>
        ) : null}
      </form>

      {working ? null : examples}

      <div aria-live="polite">
        {busy ? <Loading shape="answer" label="Searching the documents and checking citations" /> : null}
        {error ? <Notice tone="error">{error}</Notice> : null}
        {result && !busy ? <ResultView result={result} draft={question} /> : null}
      </div>

      {working ? (
        examples
      ) : (
        <p className="method">
          Behind each answer: hybrid search, a refusal gate, a grounded model call and a citation
          check. You see all of it, with tokens and timing.
        </p>
      )}
    </div>
  );
}
