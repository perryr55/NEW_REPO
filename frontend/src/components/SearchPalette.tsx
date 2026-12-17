import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, sender } from "../api";

// ⌘K: searches what is already on your Mac (hybrid keyword + meaning search,
// no model calls). "Ask Hermes" hands the question to the agent instead.
export default function SearchPalette({ onClose }: { onClose: () => void }) {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [xray, setXray] = useState(true);
  const [filter, setFilter] = useState("all");
  const [answer, setAnswer] = useState<{ text?: string; error?: string; busy?: boolean } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const nav = useNavigate();

  useEffect(() => { input.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  useEffect(() => {
    if (q.trim().length < 2) { setRes(null); return; }
    const t = setTimeout(() => {
      setBusy(true);
      api(`/api/search?q=${encodeURIComponent(q.trim())}`).then(setRes).catch((e) => setRes({ error: e.message })).finally(() => setBusy(false));
    }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const askHermes = async () => {
    if (!q.trim()) return;
    setAnswer({ busy: true });
    try {
      const r = await api("/api/ask", { body: { question: q.trim() } });
      setAnswer(r.ok ? { text: r.answer } : { error: r.error });
    } catch (e: any) { setAnswer({ error: e.message }); }
  };
  const go = (path: string) => { onClose(); nav(path); };
  const n = { people: res?.people?.length ?? 0, labs: res?.labs?.length ?? 0, mail: (res?.mail?.length ?? 0) + (res?.reads?.length ?? 0), openings: res?.opportunities?.length ?? 0 };
  const total = n.people + n.labs + n.mail + n.openings;
  const show = (k: string) => filter === "all" || filter === k;

  return (
    <div className="scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="palette" role="dialog" aria-modal="true" aria-label="Search everything">
        <div style={{ padding: "18px 22px", borderBottom: "1px solid var(--line)", display: "flex", gap: 14, alignItems: "center" }}>
          <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><circle cx="9" cy="9" r="7" stroke="#C8F169" strokeWidth="2.5" fill="none" /><path d="M14 14l6 6" stroke="#C8F169" strokeWidth="2.5" strokeLinecap="round" /></svg>
          <label htmlFor="pal" className="sr">Search everything</label>
          <input id="pal" ref={input} value={q} onChange={(e) => { setQ(e.target.value); setAnswer(null); }}
            onKeyDown={(e) => { if (e.key === "Tab" && q.trim()) { e.preventDefault(); askHermes(); } }}
            placeholder="Search mail, people, papers and openings…" style={{ flex: 1, minWidth: 0, background: "transparent", border: 0, color: "var(--text)", font: "500 20px var(--body)", outline: "none" }} />
          <button className="btn sm" aria-pressed={xray} onClick={() => setXray(!xray)}
            style={xray ? { borderColor: "var(--lime)", color: "var(--lime)" } : {}}>X-ray</button>
        </div>

        {res && !res.error && (
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", padding: "12px 22px", borderBottom: "1px solid var(--line)" }}>
            {([["all", "All", total], ["people", "People", n.people], ["labs", "Labs and papers", n.labs], ["mail", "Mail", n.mail], ["openings", "Openings", n.openings]] as const).map(([k, l, c]) => (
              <button key={k} type="button" className="mono" onClick={() => setFilter(k)} style={{ cursor: "pointer", fontSize: 10, borderRadius: 999, padding: "7px 12px", border: "1px solid #33333D", background: filter === k ? "#F4F4F6" : "transparent", color: filter === k ? "#0C0C10" : "#F4F4F6" }}>{l} · {c}</button>
            ))}
          </div>
        )}
        <button onClick={askHermes} disabled={!q.trim()} style={{ display: "flex", gap: 14, alignItems: "center", padding: "14px 22px", border: 0, background: "var(--lime)", color: "var(--ink)", cursor: "pointer", textAlign: "left" }}>
          <span className="anton" style={{ fontSize: 20 }}>Ask Hermes</span>
          <span style={{ flex: 1, fontSize: 14 }}>Look beyond what I already have: web, papers and lab pages. About a minute.</span>
          <span className="kb" style={{ color: "var(--ink)", borderColor: "var(--ink)" }}>Tab</span>
        </button>

        <div style={{ overflowY: "auto" }}>
          {answer && (
            <div style={{ padding: "16px 22px", borderBottom: "1px solid var(--line)" }}>
              {answer.busy && <p className="mono dim">Hermes is working…</p>}
              {answer.error && <p className="err">{answer.error}</p>}
              {answer.text && <div style={{ whiteSpace: "pre-wrap", lineHeight: 1.6, fontSize: 15 }}>{answer.text}</div>}
            </div>
          )}
          {busy && <p className="mono dim" style={{ padding: "14px 22px" }}>Searching…</p>}
          {res?.error && <p className="err" style={{ margin: 16 }}>{res.error}</p>}
          {res && !res.error && total === 0 && !busy && <p className="muted" style={{ padding: "16px 22px" }}>Nothing on your Mac matches. Try Ask Hermes.</p>}

          {res?.people?.length > 0 && show("people") && <Group label="People">
            {res.people.map((p: any) => <Row key={p.email} icon={(p.name || p.email).slice(0, 2).toUpperCase()} color="#C8F169" title={`${p.name || p.email}${p.org ? " · " + p.org : ""}`}
              sub={`${p.relationship} · ${p.sent + p.received} emails${p.last_contact ? " · last " + p.last_contact.slice(0, 10) : ""}`} tag="evidence" onClick={() => go(`/people?email=${encodeURIComponent(p.email)}`)} />)}
          </Group>}
          {res?.labs?.length > 0 && show("labs") && <Group label="Labs and papers">
            {res.labs.map((l: any) => <Row key={l.author_id} icon="P" color="#8C97FF" title={l.name} sub={`${l.institution ?? "OpenAlex"} · ${l.topic ?? ""}`} tag="paper" onClick={() => go(`/opportunities?tab=research&author=${l.author_id}`)} />)}
          </Group>}
          {res?.mail?.length > 0 && show("mail") && <Group label={`Your mail · ${res.retrieval?.mode ?? ""} · confidence ${res.confidence?.level ?? "?"}`}>
            {res.mail.map((m: any) => (
              <Row key={m.thread_id} icon="M" color="#FF8A3C" title={m.subject || "(no subject)"} sub={`${sender(m.from)} · ${m.date}`} tag="thread"
                onClick={() => go(`/inbox?thread=${encodeURIComponent(m.thread_id)}`)}>
                {xray && m.why && <XRay why={m.why} />}
              </Row>
            ))}
          </Group>}
          {res?.reads?.length > 0 && show("mail") && <Group label="Newsletter reads">
            {res.reads.map((r: any) => <Row key={r.item_id} icon="R" color="#5361FF" title={r.title} sub={`${r.source} · ${r.kind}`} tag="read" onClick={() => go(`/inbox?read=${r.item_id}`)} />)}
          </Group>}
          {res?.opportunities?.length > 0 && show("openings") && <Group label="Openings">
            {res.opportunities.map((o: any) => <Row key={o.opportunity_id} icon="O" color="#F3B4FF" title={o.title || "Untitled role"} sub={`${o.org ?? ""}${o.deadline ? " · closes " + o.deadline.slice(0, 10) : ""}`} tag={(o.sources ?? []).includes("web") ? "quote verified" : "from mail"} onClick={() => go(`/opportunities?id=${o.opportunity_id}`)} />)}
          </Group>}
        </div>
        <div style={{ display: "flex", gap: 18, flexWrap: "wrap", padding: "12px 22px", borderTop: "1px solid var(--line)", fontSize: 12, color: "var(--dim)" }}>
          <span><span className="kb">Tab</span> ask Hermes instead</span><span><span className="kb">Esc</span> close</span>
          <span style={{ marginLeft: "auto" }}>Searches only what’s on your Mac · no model calls</span>
        </div>
      </div>
    </div>
  );
}

function Group({ label, children }: { label: string; children: any }) {
  return <div><div className="mono dim" style={{ fontSize: 10, padding: "14px 22px 6px" }}>{label}</div>{children}</div>;
}

function Row({ icon, color, title, sub, onClick, children, tag }: any) {
  return (
    <button onClick={onClick} style={{ display: "flex", gap: 14, width: "100%", padding: "12px 22px", background: "transparent", border: 0, color: "var(--text)", textAlign: "left", cursor: "pointer" }}>
      <span aria-hidden="true" style={{ flex: "0 0 auto", width: 34, height: 34, borderRadius: 10, background: color, color: "var(--ink)", display: "flex", alignItems: "center", justifyContent: "center", fontWeight: 700 }}>{icon}</span>
      <span style={{ flex: 1, minWidth: 0 }}>
        <span style={{ display: "flex", justifyContent: "space-between", gap: 10 }}><span style={{ fontWeight: 600, fontSize: 15 }}>{title}</span>{tag && <span className="mono" style={{ fontSize: 10, color: tag === "quote verified" || tag === "evidence" ? "#C8F169" : "#A1A1AA" }}>{tag}</span>}</span>
        <span style={{ display: "block", fontSize: 13, color: "var(--muted)", marginTop: 3 }}>{sub}</span>
        {children}
      </span>
    </button>
  );
}

function XRay({ why }: { why: any }) {
  const pct = (rank: number | null) => (rank ? Math.max(8, 100 - (rank - 1) * 2) : 0);
  return (
    <span style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 10, alignItems: "center" }}>
      <span style={{ display: "flex", alignItems: "center", gap: 6 }}><span className="mono dim" style={{ fontSize: 10 }}>words</span>
        <span className="bar" style={{ width: 70, height: 6 }}><span style={{ width: `${pct(why.bm25_rank)}%`, background: "var(--yellow)" }} /></span>
        <span className="mono" style={{ fontSize: 10 }}>{why.bm25_rank ? `#${why.bm25_rank}` : "—"}</span></span>
      <span style={{ display: "flex", alignItems: "center", gap: 6 }}><span className="mono dim" style={{ fontSize: 10 }}>meaning</span>
        <span className="bar" style={{ width: 70, height: 6 }}><span style={{ width: `${pct(why.dense_rank)}%`, background: "var(--peri)" }} /></span>
        <span className="mono" style={{ fontSize: 10 }}>{why.dense_rank ? `#${why.dense_rank}` : "—"}</span></span>
      <span className="mono" style={{ fontSize: 10, color: "var(--lime)" }}>fused {why.rrf}</span>
      {why.cosine != null && <span className="mono dim" style={{ fontSize: 10 }}>cosine {why.cosine}</span>}
    </span>
  );
}
