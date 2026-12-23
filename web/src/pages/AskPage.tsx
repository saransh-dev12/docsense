import { useState, type FormEvent, type KeyboardEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { Loading, Notice, Tag } from "../components";
import { formatMoney, humanize } from "../format";
import { messageOf, useAsync, type AsyncState } from "../hooks";
import type {
  AgentResponse,
  AnswerResponse,
  CitationView,
  DocumentPage as DocumentList,
} from "../types";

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

/** The part of a passage around the first figure the answer also states, with those figures marked. */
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
      {start > 0 ? "… " : ""}
      {shown.map((part, index) =>
        index % 2 === 1 && figures.has(part) ? <mark key={index}>{part}</mark> : part,
      )}
      {snippet.length >= SNIPPET_LIMIT ? " …" : ""}
    </blockquote>
  );
}

function SourceCard({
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
      <p className="source-title">
        <span className="source-number">{number}</span>
        {href ? <Link to={href}>{title}</Link> : <strong>{title}</strong>}
      </p>
      {citation.section_title ? <p className="source-section">{citation.section_title}</p> : null}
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

function AgentSteps({ response }: { response: AgentResponse }) {
  if (response.steps.length === 0) {
    return <p className="answer-foot">The agent did not call any tool.</p>;
  }
  return (
    <section aria-labelledby="steps-heading" className="steps">
      <h3 id="steps-heading">Tool calls</h3>
      <ol>
        {response.steps.map((step, index) => (
          <li key={`${step.tool}-${index}`}>
            <Tag value={step.ok ? "succeeded" : "failed"} tone={step.ok ? "good" : "bad"} />
            <code>{step.tool}</code>
            <code className="muted">{JSON.stringify(step.args)}</code>
            {step.ok ? null : <span className="muted">{step.error ?? "unknown error"}</span>}
          </li>
        ))}
      </ol>
    </section>
  );
}

function ResultView({ result, draft }: { result: Answered; draft: string }) {
  const { response, mode, question } = result;
  const answered = response.status === "answered";
  const sources = response.citations.length;
  return (
    <section aria-labelledby="answer-heading" className="result">
      <div className="panel answer">
        <div className="answer-head">
          <h2 id="answer-heading">
            <Tag
              value={
                answered ? `Answered from ${sources} ${sources === 1 ? "source" : "sources"}` : "Not answered"
              }
              tone={answered ? "good" : "warn"}
            />
          </h2>
          {response.trace_ids.length > 0 ? (
            <p className="answer-traces">
              Traced as{" "}
              {response.trace_ids.map((traceId, index) => (
                <span key={traceId}>
                  {index > 0 ? ", " : ""}
                  <Link to={`/traces/${traceId}`} aria-label={`trace ${traceId}`}>
                    #{traceId}
                  </Link>
                </span>
              ))}
            </p>
          ) : null}
        </div>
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
              DocSense does not guess from general knowledge. Try an example above, or{" "}
              <Link to="/library">look through the library</Link>.
            </p>
          </>
        )}
        {response.dropped_citation_ids.length > 0 ? (
          <Notice tone="info">
            {response.dropped_citation_ids.length} citation(s) from the model were not in the
            retrieved evidence and were removed.
          </Notice>
        ) : null}
        {mode === "agent" && "steps" in response ? <AgentSteps response={response} /> : null}
      </div>

      {response.citations.length > 0 ? (
        <section aria-labelledby="citations-heading">
          <h3 id="citations-heading" className="section-title">
            Sources <span>{response.citations.length}</span>
          </h3>
          <ul className="sources">
            {response.citations.map((citation, index) => (
              <SourceCard
                key={citation.id}
                citation={citation}
                number={index + 1}
                answer={response.answer ?? ""}
              />
            ))}
          </ul>
        </section>
      ) : null}
    </section>
  );
}

const TYPE_GROUPS: { type: string; label: string }[] = [
  { type: "invoice", label: "Supplier invoices" },
  { type: "menu", label: "Menus" },
  { type: "sop", label: "Standard procedures" },
  { type: "policy", label: "Policies" },
];

type DocumentsState = AsyncState<DocumentList>;

/** How much there is to ask about, and what the approved invoices add up to. */
function LibraryRail({ documents }: { documents: DocumentsState }) {
  const [invoices] = useAsync(() => api.invoices({ limit: 10 }), []);

  return (
    <aside className="rail" aria-label="What DocSense can read">
      <section className="panel">
        <h2>In the library</h2>
        {documents.status === "loading" ? (
          <div role="status">
            <span className="visually-hidden">Loading the library</span>
            {TYPE_GROUPS.map((group) => (
              <span key={group.type} className="bone" aria-hidden="true" />
            ))}
          </div>
        ) : null}
        {documents.status === "error" ? <p className="muted">{documents.message}</p> : null}
        {documents.status === "ready" ? (
          <>
            <p className="rail-total">
              <strong>{documents.data.total}</strong> documents
            </p>
            <ul className="rail-list">
              {TYPE_GROUPS.map((group) => (
                <li key={group.type}>
                  <Link to={`/library?type=${group.type}`}>{group.label}</Link>
                  {documents.data.total <= documents.data.items.length ? (
                    <span>
                      {documents.data.items.filter((item) => item.doc_type === group.type).length}
                    </span>
                  ) : null}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      {invoices.status === "ready" && invoices.data.totals.length > 0 ? (
        <section className="panel">
          <h2>Approved invoice totals</h2>
          <ul className="rail-list">
            {invoices.data.totals.map((row) => (
              <li key={row.currency ?? "none"}>
                <Link to="/invoices">
                  {row.count} {row.count === 1 ? "invoice" : "invoices"}
                </Link>
                <span className="rail-money">{formatMoney(row.total, row.currency)}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </aside>
  );
}

/** Real things to look at before or after asking: the texts, and what is still waiting. */
function Overview({ documents }: { documents: DocumentsState }) {
  const [reviews] = useAsync(() => api.reviews("open"), []);
  const texts =
    documents.status === "ready"
      ? documents.data.items.filter((item) => item.doc_type !== "invoice").slice(0, 10)
      : [];

  return (
    <div className="overview">
      {texts.length > 0 ? (
        <section className="panel" aria-labelledby="texts-heading">
          <h2 id="texts-heading">Menus, policies and procedures</h2>
          <ul>
            {texts.map((item) => (
              <li key={item.id}>
                <Link to={`/documents/${item.id}`}>{item.title}</Link>
                {item.injection_flagged ? <Tag value="flagged" tone="bad" /> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {reviews.status === "ready" && reviews.data.items.length > 0 ? (
        <section className="panel" aria-labelledby="waiting-heading">
          <h2 id="waiting-heading">Waiting for a person</h2>
          <ul>
            {reviews.data.items.slice(0, 6).map((item) => (
              <li key={item.id} className="waiting">
                <Link to={`/documents/${item.document_id}`}>{item.document_title}</Link>
                <span>{item.reasons.map(humanize).join(", ")}</span>
              </li>
            ))}
          </ul>
          <p className="overview-foot">
            <Link to="/review">Open the review queue ({reviews.data.total})</Link>
          </p>
        </section>
      ) : null}
    </div>
  );
}

export function AskPage() {
  const [mode, setMode] = useState<Mode>(lastAnswer?.mode ?? "documents");
  const [question, setQuestion] = useState(lastAnswer?.question ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Answered | null>(lastAnswer);
  const [documents] = useAsync(() => api.documents({ limit: 100 }), []);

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

  return (
    <>
      <header className="hero">
        <h1 className="metal">Cited answers from your back-office documents</h1>
        <p className="lede">
          DocSense reads a restaurant's invoices, menus, policies and procedures. It answers only from
          them, shows the passage behind each answer, and says so when they do not cover the question.
        </p>
      </header>

      <div className="ask-layout">
        <div className={busy || result ? "ask-main has-result" : "ask-main"}>
          <form onSubmit={submit} className="panel composer">
            <label htmlFor="question" className="visually-hidden">
              Question
            </label>
            <textarea
              id="question"
              rows={2}
              maxLength={500}
              value={question}
              placeholder="Ask about a price, a procedure or a supplier"
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={submitOnEnter}
              aria-describedby="question-hint"
            />
            <div className="composer-bar">
              <fieldset className="segmented mode-switch">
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
              <p className="hint" id="question-hint">
                {mode === "agent"
                  ? "Searches text or queries invoice totals. Never writes its own SQL."
                  : `${question.length} of 500 characters`}
              </p>
              <button type="submit" className="button-primary" disabled={busy}>
                {busy ? "Asking…" : "Ask"}
              </button>
            </div>
          </form>

          <div className="examples">
            <p id="examples-label">Try one</p>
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

          <div aria-live="polite">
            {busy ? <Loading shape="answer" label="Searching the documents and checking citations" /> : null}
            {error ? <Notice tone="error">{error}</Notice> : null}
            {result && !busy ? <ResultView result={result} draft={question} /> : null}
          </div>

          {!result && !busy ? (
            <section className="panel how" aria-label="How an answer is made">
              <div>
                <h2>Searches the documents</h2>
                <p>Word search and meaning search together pick the passages closest to the question.</p>
              </div>
              <div>
                <h2>Answers only from them</h2>
                <p>If nothing relevant is found, or the passages do not answer it, you get a refusal.</p>
              </div>
              <div>
                <h2>Checks every citation</h2>
                <p>A cited passage must be one that was retrieved. An answer with none is withheld.</p>
              </div>
            </section>
          ) : null}

          <Overview documents={documents} />
        </div>
        <LibraryRail documents={documents} />
      </div>
    </>
  );
}
