import { NavLink, Route, Routes } from "react-router-dom";

import { useAdmin } from "./auth";
import { AskPage } from "./pages/AskPage";
import { DocumentPage } from "./pages/DocumentPage";
import { InvoicesPage } from "./pages/InvoicesPage";
import { LibraryPage } from "./pages/LibraryPage";
import { ReviewPage } from "./pages/ReviewPage";
import { SignInPage } from "./pages/SignInPage";
import { TraceDetailPage, TracesPage } from "./pages/TracesPage";
import { UploadPage } from "./pages/UploadPage";

const links = [
  { to: "/", label: "Library" },
  { to: "/ask", label: "Ask" },
  { to: "/invoices", label: "Invoices" },
  { to: "/review", label: "Review" },
  { to: "/traces", label: "Traces" },
  { to: "/upload", label: "Upload" },
];

function Header() {
  const { signedIn } = useAdmin();
  return (
    <header className="site-header">
      <div className="site-header-inner">
        <p className="site-name">
          <NavLink to="/">DocSense</NavLink>
        </p>
        <nav aria-label="Main">
          <ul className="nav-list">
            {links.map((link) => (
              <li key={link.to}>
                <NavLink to={link.to} end={link.to === "/"}>
                  {link.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
        <p className="admin-state">
          <NavLink to="/admin">{signedIn ? "Admin signed in" : "Admin sign-in"}</NavLink>
        </p>
      </div>
    </header>
  );
}

function NotFound() {
  return (
    <section>
      <h1>Page not found</h1>
      <p>
        The address does not match a page. Use the navigation above to go to the library, questions,
        invoices, review, traces or upload.
      </p>
    </section>
  );
}

export function App() {
  return (
    <>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <Header />
      <main id="main" className="page">
        <Routes>
          <Route path="/" element={<LibraryPage />} />
          <Route path="/documents/:id" element={<DocumentPage />} />
          <Route path="/ask" element={<AskPage />} />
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
