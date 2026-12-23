import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useAdmin } from "../auth";
import { ErrorNotice, Field, Notice, Tag } from "../components";
import { humanize } from "../format";
import { messageOf } from "../hooks";
import type { IngestResponse } from "../types";

const ACCEPT = ".pdf,.txt,.md,application/pdf,text/plain,text/markdown";

export function UploadPage() {
  const { signedIn } = useAdmin();
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<IngestResponse | null>(null);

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

  return (
    <>
      <h1>Upload a document</h1>
      <p>
        This is a public demo: anyone can read what you upload. Use synthetic documents only.
      </p>
      <p>
        PDF, UTF-8 text or Markdown, up to 5 MB and 30 PDF pages. The document is classified, its text
        is split into sections, and invoices are extracted and checked. Identical files are not stored
        twice.
      </p>
      {!signedIn ? (
        <Notice tone="info">
          Uploads need the admin token. <Link to="/admin">Sign in as admin</Link>.
        </Notice>
      ) : null}

      <form onSubmit={submit} className="stack">
        <Field id="upload-file" label="File">
          <input
            id="upload-file"
            type="file"
            accept={ACCEPT}
            disabled={!signedIn || busy}
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </Field>
        <div>
          <button type="submit" disabled={!signedIn || busy}>
            {busy ? "Uploading…" : "Upload"}
          </button>
        </div>
      </form>

      <div aria-live="polite">
        {error ? <ErrorNotice message={error} /> : null}
        {result ? (
          <section aria-labelledby="upload-result" className="block">
            <h2 id="upload-result">{result.deduplicated ? "Already in the library" : "Uploaded"}</h2>
            <p>
              Type <Tag value={result.doc_type} /> classified by {humanize(result.classification_source)}.{" "}
              <Link to={`/documents/${result.document_id}`}>Open the document</Link>.
            </p>
            {result.invoice_status ? (
              <p>
                Invoice status{" "}
                <Tag
                  value={result.invoice_status}
                  tone={result.invoice_status === "approved" ? "good" : "warn"}
                />
              </p>
            ) : null}
            {result.review_reasons.length > 0 ? (
              <p>Needs review: {result.review_reasons.map(humanize).join(", ")}.</p>
            ) : null}
            {result.quarantined_chunks > 0 ? (
              <p>
                {result.quarantined_chunks} section(s) look like instructions to the assistant and are
                held back from every model.
              </p>
            ) : null}
          </section>
        ) : null}
      </div>
    </>
  );
}
