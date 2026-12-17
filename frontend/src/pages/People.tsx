import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, initials, useApi } from "../api";
import { ErrorBox, Loading, useToast } from "../components/ui";

// Rings: inner = you wrote to each other; middle = one-way or saved contacts;
// outer = organisations you watch or applied to. No line is ever drawn from a
// shared college or employer alone.

const CSS = `.p-ring{position:absolute;border-radius:50%;left:50%;top:50%;transform:translate(-50%,-50%)}
.p-node{position:absolute;transform:translate(-50%,-50%);display:flex;flex-direction:column;align-items:center;gap:6px;text-align:center;background:none;border:0;padding:0;cursor:pointer;color:#F4F4F6;font:inherit}
.p-dot{border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;color:#0C0C10;font-size:14px}`;

function place(n: number, r: number, offset: number) {
  return Array.from({ length: n }, (_, i) => { const a = offset + (i / Math.max(1, n)) * Math.PI * 2; return [300 + Math.cos(a) * r, 300 + Math.sin(a) * r]; });
}

export default function People() {
  const [params, setParams] = useSearchParams();
  const { data, error, loading, reload } = useApi<any>("/api/people");
  const { data: watch } = useApi<any>("/api/watchlist");
  const toast = useToast();
  const [mode, setMode] = useState<"" | "add" | "csv">("");
  const [f, setF] = useState({ email: "", name: "", org: "", role: "", path: "~/Downloads/Connections.csv" });
  const people: any[] = data?.people ?? [];
  const inner = people.filter((p) => p.relationship === "two-way").slice(0, 6);
  const middle = people.filter((p) => p.relationship !== "two-way").slice(0, 8);
  const outer = (watch?.watching ?? []).slice(0, 6);
  const sel = params.get("email") || inner[0]?.email || middle[0]?.email || null;
  const pick = (email: string) => setParams({ email });

  const submit = async () => {
    try {
      const r = mode === "add" ? await api("/api/people", { body: f }) : await api("/api/people/import", { body: { path: f.path } });
      toast(r.ok === false ? r.error : mode === "add" ? "Saved." : `Imported ${r.added_or_updated} · skipped ${r.skipped_without_email} without an email`);
      if (r.ok !== false) { setMode(""); reload(); }
    } catch (e: any) { toast(e.message); }
  };

  return (
    <div className="page" style={{ gap: 18 }}>
      <style>{CSS}</style>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">Built from your mail, your own contacts export and addresses you add</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Network</h1>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn go" onClick={() => setMode(mode === "csv" ? "" : "csv")}>Import alumni CSV</button>
          <button type="button" className="btn" onClick={() => setMode(mode === "add" ? "" : "add")}>Add a person</button>
        </div>
      </div>
      {mode && (
        <section className="card" style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
          {mode === "add" ? (["email", "name", "org", "role"] as const).map((k) => (
            <div key={k} style={{ flex: "1 1 180px" }}><label className="mono muted" htmlFor={`pf-${k}`}>{k === "org" ? "Organisation" : k}</label><input id={`pf-${k}`} className="input" style={{ marginTop: 6 }} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} placeholder={k === "email" ? "Only an address they gave you" : ""} /></div>
          )) : (
            <div style={{ flex: "1 1 420px" }}><label className="mono muted" htmlFor="pf-path">CSV you exported (Downloads, Documents or Desktop)</label><input id="pf-path" className="input" style={{ marginTop: 6 }} value={f.path} onChange={(e) => setF({ ...f, path: e.target.value })} />
              <p className="dim" style={{ fontSize: 12, margin: "6px 0 0" }}>LinkedIn: Settings › Data privacy › Get a copy of your data › Connections. Rows without an email are skipped, never guessed.</p></div>
          )}
          <button className="btn go" onClick={submit}>{mode === "add" ? "Save person" : "Import"}</button>
        </section>
      )}
      {error && <ErrorBox error={error} retry={reload} />}
      {loading && !data && <Loading what="Drawing your circle" />}
      {data && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
          <section className="card" style={{ flex: "3 1 560px", minWidth: 0, overflowX: "auto" }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 14, fontSize: 13, color: "#C9C9D1" }}>
              <span style={{ display: "flex", alignItems: "center", gap: 6 }}><span style={{ width: 12, height: 12, borderRadius: "50%", border: "2px solid #C8F169" }} />Inner ring: you wrote to each other</span>
              <span style={{ display: "flex", alignItems: "center", gap: 6 }}><span style={{ width: 12, height: 12, borderRadius: "50%", border: "2px dashed #8C97FF" }} />Middle: one-way or saved contacts</span>
              <span style={{ display: "flex", alignItems: "center", gap: 6 }}><span style={{ width: 12, height: 12, borderRadius: "50%", border: "2px dotted #52525B" }} />Outer: companies and labs you watch</span>
            </div>
            <div style={{ position: "relative", width: 600, height: 600, margin: "18px auto 0" }}>
              <div className="p-ring" style={{ width: 560, height: 560, border: "2px dotted #34343E" }} />
              <div className="p-ring" style={{ width: 400, height: 400, border: "2px dashed #3B3F7A" }} />
              <div className="p-ring" style={{ width: 220, height: 220, border: "2px solid #4D5B2A" }} />
              <div className="p-node" style={{ left: 300, top: 300, cursor: "default" }}><div className="p-dot anton" style={{ width: 84, height: 84, background: "#C8F169", fontSize: 24, fontWeight: 400 }}>You</div></div>
              {place(inner.length, 110, -1.2).map(([x, y], i) => <Node key={inner[i].email} p={inner[i]} x={x} y={y} size={44} bg="#C8F169" on={sel === inner[i].email} onClick={() => pick(inner[i].email)} />)}
              {place(middle.length, 200, -0.6).map(([x, y], i) => <Node key={middle[i].email} p={middle[i]} x={x} y={y} size={36} bg={middle[i].source === "mail" ? "#8C97FF" : "#F3B4FF"} on={sel === middle[i].email} onClick={() => pick(middle[i].email)} />)}
              {place(outer.length, 280, -0.79).map(([x, y], i) => (
                <div key={outer[i].name} className="p-node" style={{ left: x, top: y, cursor: "default" }}>
                  <div className="p-dot mono" style={{ width: 34, height: 34, background: "#26262E", color: "#F4F4F6", fontSize: 10 }}>{initials(outer[i].name)}</div>
                  <span className="mono" style={{ fontSize: 10, color: "#A1A1AA", background: "#16161C", padding: "1px 6px", borderRadius: 6 }}>{outer[i].name}</span>
                </div>
              ))}
              {!people.length && <p className="muted" style={{ position: "absolute", left: 0, right: 0, top: 360, textAlign: "center", fontSize: 14 }}>No one yet. Sync your mail, import a CSV or add a person.</p>}
            </div>
            <p className="muted" style={{ margin: "14px 0 0", fontSize: 13, textAlign: "center" }}>Sharing a college or employer is not evidence that two people know each other, so no line is drawn for it.</p>
          </section>
          <div style={{ flex: "2 1 340px", minWidth: 0, display: "flex", flexDirection: "column", gap: 14 }}>
            {sel ? <PersonCard email={sel} summary={people.find((p) => p.email === sel)} /> : <section className="card"><p className="muted">Pick someone on the rings.</p></section>}
            <section style={{ background: "#E8E8E3", color: "#0C0C10", borderRadius: 22, padding: "22px 24px" }}>
              <div className="anton" style={{ fontSize: 22 }}>House rules</div>
              <ul style={{ margin: "12px 0 0", paddingLeft: 18, fontSize: 14, lineHeight: 1.7 }}>
                <li>No guessed email addresses</li><li>One follow-up, then the thread rests</li>
                <li>Anyone who declines is never contacted again</li><li>Professional details only, each with its source</li>
              </ul>
            </section>
          </div>
        </div>
      )}
    </div>
  );
}

function Node({ p, x, y, size, bg, on, onClick }: { p: any; x: number; y: number; size: number; bg: string; on: boolean; onClick: () => void }) {
  return (
    <button type="button" className="p-node" style={{ left: x, top: y }} onClick={onClick} aria-pressed={on}>
      <div className="p-dot" style={{ width: size, height: size, background: bg, boxShadow: on ? "0 0 0 4px #0C0C10, 0 0 0 6px #F4F4F6" : "none" }}>{initials(p.name || p.email)}</div>
      <span style={{ fontSize: 12, background: "#16161C", padding: "1px 6px", borderRadius: 6, maxWidth: 130, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{(p.name || p.email.split("@")[0])}{p.org ? ` · ${p.org.split(".")[0]}` : ""}</span>
    </button>
  );
}

function PersonCard({ email, summary }: { email: string; summary: any }) {
  const { data, error, loading } = useApi<any>(`/api/people/${encodeURIComponent(email)}`);
  const toast = useToast();
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const draft = async () => {
    setBusy(true);
    try {
      const r = await api("/api/ask", { body: { question: `Use outreach_pack(kind="guidance_request", to_email="${email}") and write a short note asking for guidance (not a referral), from its facts only. Save it with draft_email and show me the text.` } });
      toast(r.ok ? "Drafted. It waits in your outbox." : r.error);
    } catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  if (loading) return <section className="card"><Loading /></section>;
  if (error) return <ErrorBox error={error} />;
  const s = summary ?? {};
  const strength = Math.min(99, (s.sent ?? 0) * 12 + (s.received ?? 0) * 6 + (s.relationship === "two-way" ? 30 : 0));
  return (
    <section className="card">
      <div className="mono muted">Who you know</div>
      <h2 className="serif" style={{ margin: "6px 0 0", fontSize: 36, lineHeight: 1.05 }}>{s.name || email}</h2>
      <div className="muted" style={{ marginTop: 4, fontSize: 14 }}>{email}{s.org ? ` · ${s.org}` : ""}{s.role ? ` · ${s.role}` : ""}</div>
      <div style={{ marginTop: 16, background: "#0F0F14", border: `1px solid ${s.relationship === "two-way" ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: "14px 16px" }}>
        <div className="between"><span style={{ fontWeight: 600 }}>{s.relationship ?? "saved"}</span><span className="anton" style={{ fontSize: 24, color: s.relationship === "two-way" ? "#C8F169" : "#8C97FF" }}>{strength}</span></div>
        <div className="soft" style={{ fontSize: 13, marginTop: 6, lineHeight: 1.5 }}>
          {s.source === "mail" ? `You sent ${s.sent}, they sent ${s.received}${s.last_contact ? `, last ${s.last_contact.slice(0, 10)}` : ""}.` : `Added from ${s.saved_as === "csv" || s.source === "csv" ? "your CSV export" : "you"}${s.note ? ` · ${s.note}` : ""}.`}
        </div>
        <div className="mono" style={{ fontSize: 10, color: "#8A8A94", marginTop: 8 }}>{s.relationship === "two-way" ? "Suggested: ask for guidance, not a referral" : "No conversation yet: write only with a clear reason"}</div>
      </div>
      {show && (
        <div className="list" style={{ marginTop: 12 }}>
          {(data?.threads ?? []).length === 0 && <p className="muted" style={{ fontSize: 13 }}>No emails with them.</p>}
          {(data?.threads ?? []).map((t: any) => <Link key={t.thread_id} to={`/inbox?thread=${encodeURIComponent(t.thread_id)}`} className="between" style={{ padding: "8px 0", color: "#F4F4F6", textDecoration: "none", fontSize: 14 }}><span>{t.subject}</span><span className="mono dim" style={{ fontSize: 10 }}>{t.last.slice(0, 10)} · {t.n}</span></Link>)}
        </div>
      )}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16 }}>
        <button className="btn go" disabled={busy} onClick={draft}>{busy ? "Drafting…" : "Draft a guidance note"}</button>
        <button className="btn" onClick={() => setShow(!show)}>{show ? "Hide our emails" : `Show our emails${data?.threads?.length ? ` · ${data.threads.length}` : ""}`}</button>
      </div>
    </section>
  );
}
