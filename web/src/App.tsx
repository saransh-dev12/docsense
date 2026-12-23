import { useEffect } from "react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";

import { useAdmin } from "./auth";
import { LogoMark, PageHead } from "./components";
import { AskPage } from "./pages/AskPage";
import { DocumentPage } from "./pages/DocumentPage";
import { InvoicesPage } from "./pages/InvoicesPage";
import { LibraryPage } from "./pages/LibraryPage";
import { ReviewPage } from "./pages/ReviewPage";
import { SignInPage } from "./pages/SignInPage";
import { TraceDetailPage, TracesPage } from "./pages/TracesPage";
import { UploadPage } from "./pages/UploadPage";

const links = [
  { to: "/", label: "Ask", match: ["/"] },
  { to: "/library", label: "Library", match: ["/library", "/documents"] },
  { to: "/invoices", label: "Invoices", match: ["/invoices"] },
  { to: "/review", label: "Review", match: ["/review"] },
  { to: "/traces", label: "Traces", match: ["/traces"] },
  { to: "/upload", label: "Upload", match: ["/upload"] },
];

function Header() {
  const { signedIn } = useAdmin();
  const { pathname } = useLocation();
  const section = `/${pathname.split("/")[1] ?? ""}`;
  return (
    <header className="site-header">
      <div className="site-header-inner">
        <Link to="/" className="site-name">
          <LogoMark />
          DocSense
        </Link>
        <nav aria-label="Main" className="site-nav">
          <ul className="segmented">
            {links.map((link) => (
              <li key={link.to}>
                <Link to={link.to} aria-current={link.match.includes(section) ? "page" : undefined}>
                  {link.label}
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <Link
          to="/admin"
          className="admin-state"
          aria-current={section === "/admin" ? "page" : undefined}
        >
          {signedIn ? <span className="tag tag-good">Admin signed in</span> : "Admin sign-in"}
        </Link>
      </div>
    </header>
  );
}

function NotFound() {
  return (
    <>
      <PageHead title="Page not found">The address does not match a page.</PageHead>
      <p>
        <Link to="/" className="button">
          Ask a question
        </Link>{" "}
        <Link to="/library" className="button">
          Open the library
        </Link>
      </p>
    </>
  );
}

/** A new page starts at the top. Scrolls this window only, never a page that frames it. */
function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

export function App() {
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <ScrollToTop />
      <Header />
      <main id="main" className="page">
        <Routes>
          <Route path="/" element={<AskPage />} />
          <Route path="/ask" element={<Navigate to="/" replace />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/documents/:id" element={<DocumentPage />} />
          <Route path="/invoices" element={<InvoicesPage />} />
          <Route path="/review" element={<ReviewPage />} />
          <Route path="/traces" element={<TracesPage />} />
          <Route path="/traces/:id" element={<TraceDetailPage />} />
          <Route path="/upload" element={<UploadPage />} />
          <Route path="/admin" element={<SignInPage />} />
          <Route path="*" element={<NotFound />} />
        </Routes>
      </main>
      <footer className="site-footer">
        <p>
          Seeded documents are synthetic sample data about a fictional restaurant. Answers come from the
          documents shown, and every citation links to the text it was drawn from.
        </p>
      </footer>
    </>
  );
}
