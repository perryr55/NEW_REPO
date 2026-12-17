import { useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation, Link } from "react-router-dom";
import { api } from "./api";
import { Helmet, ToastHost } from "./components/ui";
import SearchPalette from "./components/SearchPalette";
import Today from "./pages/Today";
import Inbox from "./pages/Inbox";
import Opportunities from "./pages/Opportunities";
import People from "./pages/People";
import Hermes from "./pages/Hermes";
import Outbox from "./pages/Outbox";
import You from "./pages/You";
import Welcome from "./pages/Welcome";
import Setup from "./pages/Setup";

function Sidebar({ onSearch, counts }: { onSearch: () => void; counts: { outbox: number; inbox: number; opp: number; name: string } }) {
  const item = (to: string, label: string, badge?: number, hot = false) => (
    <NavLink to={to} end={to === "/"} className={({ isActive }) => `nav${isActive ? " on" : ""}`}>
      {label} {badge ? <span className={`badge${hot ? " hot" : ""}`}>{badge}</span> : null}
    </NavLink>
  );
  return (
    <aside className="side">
      <Link to="/welcome" className="brand"><Helmet size={28} /><span className="anton" style={{ fontSize: 22 }}>Hermes Desk</span></Link>
      <button className="searchbtn" onClick={onSearch}>Search everything <span className="kb">⌘K</span></button>
      <nav aria-label="Main" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
        {item("/", "Today")}
        {item("/opportunities", "Opportunities", counts.opp)}
        {item("/inbox", "Inbox", counts.inbox)}
        {item("/people", "People")}
        {item("/hermes", "Hermes")}
      </nav>
      <div style={{ marginTop: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
        {item("/outbox", "Outbox", counts.outbox, true)}
        <NavLink to="/you" className={({ isActive }) => `nav${isActive ? " on" : ""}`} style={{ justifyContent: "flex-start" }}>
          <span style={{ width: 28, height: 28, borderRadius: "50%", background: "var(--orange)", color: "var(--ink)", fontWeight: 700, fontSize: 13, display: "flex", alignItems: "center", justifyContent: "center" }}>{(counts.name || "Y")[0].toUpperCase()}</span>You
        </NavLink>
        <div className="mono dim" style={{ fontSize: 10, padding: "6px 14px", display: "flex", alignItems: "center", gap: 8 }}>
          <span className="dot" style={{ width: 7, height: 7, background: "var(--lime)" }} />Hermes running locally
        </div>
      </div>
    </aside>
  );
}

export default function App() {
  const [searchOpen, setSearchOpen] = useState(false);
  const [counts, setCounts] = useState({ outbox: 0, inbox: 0, opp: 0, name: "" });
  const loc = useLocation();
  const bare = loc.pathname === "/welcome" || loc.pathname === "/setup";

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearchOpen((o) => !o); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    let live = true;
    const load = () =>
      api("/api/today").then((t) => {
        if (!live) return;
        const b = t.briefing?.counts ?? {};
        setCounts({ outbox: t.outbox ?? 0, inbox: b.priority_mail ?? 0, opp: t.pipeline?.discovered ?? b.opportunities ?? 0, name: t.setup?.name ?? "" });
      }).catch(() => {});
    load();
    const id = setInterval(load, 60000);
    return () => { live = false; clearInterval(id); };
  }, [loc.pathname]);

  const pages = (
    <Routes>
      <Route path="/" element={<Today />} />
      <Route path="/inbox" element={<Inbox />} />
      <Route path="/opportunities" element={<Opportunities />} />
      <Route path="/people" element={<People />} />
      <Route path="/hermes" element={<Hermes />} />
      <Route path="/outbox" element={<Outbox />} />
      <Route path="/you" element={<You />} />
      <Route path="/welcome" element={<Welcome onSearch={() => setSearchOpen(true)} />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="*" element={<Today />} />
    </Routes>
  );

  return (
    <ToastHost>
      {bare ? pages : (
        <div className="shell">
          <Sidebar onSearch={() => setSearchOpen(true)} counts={counts} />
          <main className="main">{pages}</main>
        </div>
      )}
      {searchOpen && <SearchPalette onClose={() => setSearchOpen(false)} />}
    </ToastHost>
  );
}
