import { useState, type FormEvent } from "react";

import { api } from "../api";
import { useAdmin } from "../auth";
import { ErrorNotice, Field, Loading, Notice } from "../components";
import { useAsync } from "../hooks";

export function SignInPage() {
  const { signedIn, signIn, signOut } = useAdmin();
  const [health] = useAsync(() => api.health(), []);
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
      <h1>Admin sign-in</h1>
      <p>
        Uploads and review actions require the admin token configured on the server. The token is kept
        in this browser tab only and is cleared when the tab closes.
      </p>

      {health.status === "loading" ? <Loading label="Checking the server" /> : null}
      {health.status === "error" ? <ErrorNotice message={health.message} /> : null}
      {health.status === "ready" && !health.data.admin_enabled ? (
        <Notice tone="info">
          Writes are disabled on this server because no admin token is configured.
        </Notice>
      ) : null}

      {signedIn ? (
        <section aria-labelledby="signed-in-heading" className="block">
          <h2 id="signed-in-heading">Signed in for this tab</h2>
          <button type="button" onClick={signOut}>
            Sign out
          </button>
        </section>
      ) : (
        <form onSubmit={submit} className="stack">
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
          <div>
            <button type="submit" disabled={!draft.trim()}>
              Sign in
            </button>
          </div>
        </form>
      )}
    </>
  );
}
