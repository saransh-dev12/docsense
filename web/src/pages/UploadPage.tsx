import { useState, type DragEvent, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useAdmin } from "../auth";
import { ErrorNotice, Notice, PageHead, Tag } from "../components";
import { humanize } from "../format";
import { messageOf } from "../hooks";
import type { IngestResponse } from "../types";

const ACCEPT = ".pdf,.txt,.md,application/pdf,text/plain,text/markdown";

export function UploadPage() {
  const { signedIn } = useAdmin();
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<IngestResponse | null>(null);
  const locked = !signedIn || busy;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) {
      setError("Choose a PDF, text or Markdown file first.");
      return;
    }
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      setResult(await api.upload(file));
    } catch (caught) {
      setError(messageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function drop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault();
    setDragging(false);
    if (!locked) {
      setFile(event.dataTransfer.files[0] ?? null);
    }
  }

  return (
    <>
      <PageHead title="Upload a document">
        This is a public demo: anyone can read what you upload. Use synthetic documents only.
      </PageHead>

      {!signedIn ? (
        <Notice tone="info">
          <span>
            Uploads need the admin token. <Link to="/admin">Sign in as admin</Link>.
          </span>
        </Notice>
      ) : null}

      <div className="split">
        <form onSubmit={submit} className="panel upload-form">
          <label
            htmlFor="upload-file"
            className={`dropzone${dragging ? " dragging" : ""}${locked ? " locked" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setDragging(!locked);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={drop}
          >
            <span className="dropzone-title">
              {file ? file.name : "Drop a file here, or choose one"}
            </span>
            <span className="muted">PDF, UTF-8 text or Markdown. Up to 5 MB and 30 PDF pages.</span>
            <input
              id="upload-file"
              type="file"
              aria-label="File"
              accept={ACCEPT}
              disabled={locked}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
          </label>
          <button type="submit" className="button-primary" disabled={locked}>
            {busy ? "Uploading…" : "Upload"}
          </button>
        </form>

        <section className="panel steps-panel" aria-labelledby="after-upload">
          <h2 id="after-upload">What happens to a file</h2>
          <dl>
            <dt>It is classified</dt>
            <dd>Invoice, menu, policy or procedure. Clear cases are decided by rules.</dd>
            <dt>It is split into sections</dt>
            <dd>Sections that read like instructions to the assistant are held back.</dd>
            <dt>Invoices are extracted and checked</dt>
            <dd>Anything that does not add up goes to the review queue.</dd>
            <dt>Copies are recognised</dt>
            <dd>Identical files are not stored twice.</dd>
          </dl>
        </section>
      </div>

      <div aria-live="polite">
        {error ? <ErrorNotice message={error} /> : null}
        {result ? (
          <section aria-labelledby="upload-result" className="panel block">
            <h2 id="upload-result">{result.deduplicated ? "Already in the library" : "Uploaded"}</h2>
            <p className="meta-line">
              <Tag value={result.doc_type} tone="info" />
              <span>Classified by {humanize(result.classification_source).toLowerCase()}</span>
              {result.invoice_status ? (
                <Tag
                  value={result.invoice_status}
                  tone={result.invoice_status === "approved" ? "good" : "warn"}
                />
              ) : null}
            </p>
            {result.review_reasons.length > 0 ? (
              <p>Needs review: {result.review_reasons.map(humanize).join(", ")}.</p>
            ) : null}
            {result.quarantined_chunks > 0 ? (
              <p>
                {result.quarantined_chunks} section(s) look like instructions to the assistant and are
                held back from every model.
              </p>
            ) : null}
            <p>
              <Link to={`/documents/${result.document_id}`}>Open the document</Link>
            </p>
          </section>
        ) : null}
      </div>
    </>
  );
}
