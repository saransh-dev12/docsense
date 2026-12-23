import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useAdmin } from "../auth";
import { ErrorNotice, Field, Loading, Notice, PageHead, Tag } from "../components";
import { useAsync } from "../hooks";

export function SignInPage() {
  const { signedIn, signIn, signOut } = useAdmin();
  const [health, reload] = useAsync(() => api.health(), []);
  const [draft, setDraft] = useState("");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draft.trim()) {
      signIn(draft);
      setDraft("");
    }
  }

  return (
    <>
      <PageHead title="Admin sign-in">
        Uploads and review actions require the admin token configured on the server. The token is kept
        in this browser tab only and is cleared when the tab closes.
      </PageHead>

      {health.status === "loading" ? <Loading label="Checking the server" shape="answer" /> : null}
      {health.status === "error" ? <ErrorNotice message={health.message} onRetry={reload} /> : null}
      {health.status === "ready" && !health.data.admin_enabled ? (
        <Notice tone="info">
          Writes are disabled on this server because no admin token is configured.
        </Notice>
      ) : null}

      <div className="split">
        {signedIn ? (
          <section aria-labelledby="signed-in-heading" className="panel sign-in">
            <h2 id="signed-in-heading">Signed in for this tab</h2>
            <p>
              <Tag value="Admin actions are available" tone="good" />
            </p>
            <button type="button" onClick={signOut}>
              Sign out
            </button>
          </section>
        ) : (
          <form onSubmit={submit} className="panel sign-in">
            <Field id="admin-token" label="Admin token">
              <input
                id="admin-token"
                type="password"
                autoComplete="off"
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                spellCheck={false}
              />
            </Field>
            <button type="submit" className="button-primary" disabled={!draft.trim()}>
              Sign in
            </button>
          </form>
        )}

        <section className="panel steps-panel" aria-labelledby="admin-unlocks">
          <h2 id="admin-unlocks">What signing in unlocks</h2>
          <dl>
            <dt>
              <Link to="/upload">Upload documents</Link>
            </dt>
            <dd>Add PDF, text or Markdown files to the library.</dd>
            <dt>
              <Link to="/review">Approve and correct invoices</Link>
            </dt>
            <dd>Each change is recorded.</dd>
            <dt>
              <Link to="/traces">Read question text in traces</Link>
            </dt>
            <dd>Visitors see the measurements, not what was asked.</dd>
          </dl>
          <p className="muted">
            Browsing and asking need no account. <Link to="/">Ask a question</Link>.
          </p>
        </section>
      </div>
    </>
  );
}
