import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useApi } from "../api";
import { ErrorBox, Loading, useToast } from "../components/ui";

// First run: four postage stamps. Only Gmail is needed; each stamp does the
// real step (or shows the one command it needs) and is postmarked when done.

const STAMPS = [
  { key: "gmail", label: "Your Gmail", color: "#FF8A3C", need: "needed", tilt: -1.5 },
  { key: "cv", label: "Your CV", color: "#8C97FF", need: "optional", tilt: 1 },
  { key: "interests", label: "What you’re after", color: "#F3B4FF", need: "optional", tilt: -0.5 },
  { key: "whatsapp", label: "Where to reach you", color: "#FFD84D", need: "optional", tilt: 1.2 },
];
const GOALS = ["Internships", "Research positions", "Quant finance", "Machine learning", "Software engineering", "Data science"];
const chip = (on: boolean) => ({ border: "1px solid #33333D", borderRadius: 999, padding: "12px 18px", minHeight: 46, font: "600 14px Inter,sans-serif", cursor: "pointer", background: on ? "#C8F169" : "transparent", color: on ? "#0C0C10" : "#F4F4F6" });

const CATS: [string, string][] = [["research", "Research"], ["software", "Software"], ["data", "Data"], ["ai_ml", "AI and ML"],
  ["product", "Product"], ["design", "Design"], ["finance", "Finance"], ["consulting", "Consulting"], ["marketing", "Marketing"],
  ["sales", "Sales"], ["operations", "Operations"], ["hr", "People and HR"], ["law", "Law and policy"], ["health", "Health"],
  ["education", "Education"], ["core_engineering", "Core engineering"], ["creative", "Creative"], ["public_social", "Social impact"],
  ["general", "General"]];

export default function Setup() {
  const { data, error, loading, reload } = useApi<any>("/api/today");
  const { data: inbox } = useApi<any>("/api/inbox");
  const [step, setStep] = useState(0);
  const [busy, setBusy] = useState(false);
  const [cvPath, setCvPath] = useState("~/Documents/CV.pdf");
  const [cvCat, setCvCat] = useState("");
  const [cvName, setCvName] = useState("");
  const [about, setAbout] = useState("");
  const [goals, setGoals] = useState<string[]>([]);
  const toast = useToast();
  const nav = useNavigate();
  if (loading && !data) return <Wrap><Loading what="Checking what's set up" /></Wrap>;
  if (error) return <Wrap><ErrorBox error={error} retry={reload} /></Wrap>;
  if (!data) return null;
  const done = Object.fromEntries(data.setup.steps.map((s: any) => [s.key, s.done]));
  const next = () => setStep((s) => Math.min(3, s + 1));
  const copy = (t: string) => navigator.clipboard?.writeText(t).then(() => toast("Copied."), () => toast(t));
  const ask = async (q: string, ok: string) => {
    setBusy(true);
    try { const r = await api("/api/ask", { body: { question: q } }); toast(r.ok ? ok : r.error); reload(); } catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  const saveGoals = async () => {
    if (!goals.length) return next();
    try { const r = await api("/api/profile/update", { body: { fields: { preferences: { target_roles: goals } } } }); toast(r.ok === false ? r.error : "Saved. Rankings will use this."); reload(); next(); } catch (e: any) { toast(e.message); }
  };
  const sweep = async () => {
    setBusy(true);
    try { const r = await api("/api/sync", { method: "POST" }); toast(r.ok ? `Read ${r.added ?? 0} emails.` : r.error); if (r.ok) nav("/"); } catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  const Cmd = ({ c }: { c: string }) => <div className="well between" style={{ fontFamily: "var(--mono)", fontSize: 14, marginTop: 14 }}><code>{c}</code><button className="btn sm" onClick={() => copy(c)}>Copy</button></div>;
  const counts = inbox?.counts;

  return (
    <Wrap>
      <div>
        <p className="mono" style={{ margin: 0, color: "#C8F169" }}>First run</p>
        <h1 className="anton" style={{ margin: "10px 0 0", fontSize: "clamp(56px,8vw,104px)" }}>Four stamps and<br />I’m on my way.</h1>
        <p style={{ margin: "16px 0 0", fontSize: 17, color: "#C9C9D1", maxWidth: 620, lineHeight: 1.55 }}>Only the first one is needed. Skip the rest and I’ll learn from your mail instead. You can add anything later.</p>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 18 }}>
        {STAMPS.map((s, i) => (
          <button key={s.key} type="button" onClick={() => setStep(i)} aria-pressed={step === i} style={{ position: "relative", cursor: "pointer", border: 0, padding: 10, background: "#F4F4F6", borderRadius: 6, textAlign: "left", transform: `rotate(${s.tilt}deg)`, outline: step === i ? "3px solid #C8F169" : "none", outlineOffset: 4 }}>
            <span style={{ display: "block", border: "2px dashed #0C0C10", borderRadius: 3, background: s.color, padding: "18px 16px", minHeight: 150, color: "#0C0C10" }}>
              <span className="mono" style={{ fontSize: 10, display: "block" }}>0{i + 1} · {s.need}</span>
              <span className="serif" style={{ display: "block", fontSize: 34, lineHeight: 1, marginTop: 28 }}>{s.label}</span>
            </span>
            {done[s.key] && <span aria-label="done" style={{ position: "absolute", right: -18, top: -18, width: 78, height: 78, borderRadius: "50%", border: "3px solid #0C0C10", display: "flex", alignItems: "center", justifyContent: "center", transform: "rotate(-14deg)", background: "#F4F4F6" }}><span className="mono" style={{ fontSize: 10, color: "#0C0C10", textAlign: "center", lineHeight: 1.4 }}>Done<br />✓</span></span>}
          </button>
        ))}
      </div>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 18, alignItems: "stretch" }}>
        <section style={{ flex: "3 1 560px", minWidth: 0, background: "#16161C", border: "1px solid #26262E", borderRadius: 24, padding: 30 }}>
          {step === 0 && (<div>
            <div className="mono" style={{ color: "#FF8A3C" }}>Stamp 1 · needed</div>
            <h2 className="anton" style={{ margin: "10px 0 0", fontSize: 44 }}>Let me read your mail</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(200px,1fr))", gap: 12, marginTop: 20 }}>
              {[["Read", "To sort, find dates and openings", false], ["Draft", "Replies you can edit", false], ["Send, only when you say", "Every email asks you first", true]].map(([t, d, hi]) => (
                <div key={String(t)} style={{ background: "#0F0F14", border: `1px solid ${hi ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: 16 }}><div style={{ fontWeight: 600 }}>{t}</div><div className="muted" style={{ fontSize: 14, marginTop: 4 }}>{d}</div></div>
              ))}
            </div>
            {!done.gmail && <><p className="soft" style={{ marginTop: 20 }}>In a terminal, from the backend folder, sign in once with Google:</p><Cmd c="python gmail_quickstart.py" /></>}
            <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 24, alignItems: "center" }}>
              <span style={{ display: "flex", alignItems: "center", gap: 10, background: "#0F0F14", border: `1px solid ${done.gmail ? "#C8F169" : "#FF8A3C"}`, borderRadius: 999, padding: "12px 18px", fontSize: 14 }}><span className="dot" style={{ width: 8, height: 8, background: done.gmail ? "#C8F169" : "#FF8A3C" }} />{done.gmail ? "Connected · your Gmail" : "Not connected yet"}</span>
              {done.gmail ? <button type="button" style={chip(true)} onClick={next}>Next stamp</button> : <button type="button" style={chip(false)} onClick={reload}>I’ve done it, check again</button>}
            </div>
          </div>)}
          {step === 1 && (<div>
            <div className="mono" style={{ color: "#8C97FF" }}>Stamp 2 · optional</div>
            <h2 className="anton" style={{ margin: "10px 0 0", fontSize: 44 }}>Show me who you are</h2>
            <div style={{ marginTop: 20, border: "2px dashed #3B3F7A", borderRadius: 18, padding: 26, background: "#101018" }}>
              <div style={{ display: "flex", gap: 14, alignItems: "center" }}>
                <svg width="56" height="56" viewBox="0 0 56 56" aria-hidden="true"><rect x="12" y="6" width="32" height="44" rx="6" fill="#8C97FF" /><path d="M20 20h16M20 28h16M20 36h10" stroke="#0C0C10" strokeWidth="3" /></svg>
                <div><div style={{ fontWeight: 600 }}>Where is your CV?</div><div className="muted" style={{ fontSize: 14, marginTop: 4 }}>PDF or Word · read on your Mac · you confirm every fact</div></div>
              </div>
              <div style={{ display: "flex", gap: 10, marginTop: 14, flexWrap: "wrap" }}>
                <input className="input" style={{ flex: "1 1 280px" }} value={cvPath} onChange={(e) => setCvPath(e.target.value)} aria-label="Path to your CV" />
                <button className="btn go" disabled={busy || !cvCat} onClick={() => ask(`Build my candidate profile from my CV at ${cvPath}. Use load_cv(path, category="${cvCat}", cv_name="${cvName || CATS.find((c) => c[0] === cvCat)?.[1] + " CV"}") - I chose this - then submit_cv_extraction; only facts from the file.`, "Hermes read and filed your CV. Check the facts on the You page.")}>{busy ? "Reading…" : "Read my CV"}</button>
              </div>
              <div className="mono muted" style={{ fontSize: 10, marginTop: 14 }}>What is this CV for? Different CVs for different paths are welcome; add more on the You page.</div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8 }}>
                {CATS.map(([k, l]) => <button key={k} type="button" className="chip" onClick={() => setCvCat(k)} style={{ cursor: "pointer", border: 0, background: cvCat === k ? "#8C97FF" : "#26262E", color: cvCat === k ? "#0C0C10" : "#C9C9D1" }}>{l}</button>)}
              </div>
              <input className="input" style={{ marginTop: 10 }} placeholder="Name it, e.g. Research CV (optional)" value={cvName} onChange={(e) => setCvName(e.target.value)} />
            </div>
            <label htmlFor="about" className="mono" style={{ display: "block", color: "#A1A1AA", marginTop: 18 }}>Or tell me in a sentence</label>
            <textarea id="about" rows={2} value={about} onChange={(e) => setAbout(e.target.value)} placeholder="2nd-year ECE student at IIT Kharagpur, into ML and quant finance" style={{ width: "100%", marginTop: 8, background: "#0C0C10", border: "1px solid #33333D", borderRadius: 14, padding: 14, color: "#F4F4F6", font: "15px Inter,sans-serif" }} />
            <div style={{ display: "flex", gap: 10, marginTop: 18, flexWrap: "wrap" }}>
              <button type="button" style={chip(true)} disabled={busy} onClick={() => (about.trim() ? ask(`Save these facts about me with update_profile, using only my words: "${about.trim()}"`, "Saved what you told me.").then(next) : next())}>Next stamp</button>
              <button type="button" style={chip(false)} onClick={next}>Skip, learn from my mail</button>
            </div>
          </div>)}
          {step === 2 && (<div>
            <div className="mono" style={{ color: "#F3B4FF" }}>Stamp 3 · optional</div>
            <h2 className="anton" style={{ margin: "10px 0 0", fontSize: 44 }}>What are we after?</h2>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginTop: 20 }}>
              {GOALS.map((g) => <button key={g} type="button" style={chip(goals.includes(g))} onClick={() => setGoals(goals.includes(g) ? goals.filter((x) => x !== g) : [...goals, g])}>{g}</button>)}
            </div>
            <p className="muted" style={{ fontSize: 14, marginTop: 16 }}>These become your target roles. Change them any time on the You page.</p>
            <div style={{ marginTop: 20 }}><button type="button" style={chip(true)} onClick={saveGoals}>Next stamp</button></div>
          </div>)}
          {step === 3 && (<div>
            <div className="mono" style={{ color: "#FFD84D" }}>Stamp 4 · optional</div>
            <h2 className="anton" style={{ margin: "10px 0 0", fontSize: 44 }}>Where should I find you?</h2>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(220px,1fr))", gap: 12, marginTop: 20 }}>
              <div style={{ background: "#0F0F14", border: `1px solid ${done.whatsapp ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: 18 }}><div style={{ fontWeight: 600 }}>WhatsApp</div><div className="muted" style={{ fontSize: 14, marginTop: 4 }}>Briefings, alerts, and you can ask me things</div><div className="mono" style={{ fontSize: 10, color: done.whatsapp ? "#C8F169" : "#FF8A3C", marginTop: 10 }}>{done.whatsapp ? "Gateway found · paired" : "Not paired: run hermes whatsapp"}</div></div>
              <div style={{ background: "#0F0F14", border: "1px solid #26262E", borderRadius: 16, padding: 18 }}><div style={{ fontWeight: 600 }}>Only here</div><div className="muted" style={{ fontSize: 14, marginTop: 4 }}>Nothing reaches your phone</div></div>
            </div>
            {!done.briefing && <><p className="soft" style={{ marginTop: 18 }}>To get the morning briefing, send Hermes this on WhatsApp:</p><Cmd c="Every day at 7:30, send me my daily briefing. Stay silent if nothing is new." /></>}
            <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center", marginTop: 22 }}>
              <span style={{ fontSize: 15 }}>Morning briefing at</span>
              <span className="anton" style={{ fontSize: 44, background: "#E8E8E3", color: "#0C0C10", borderRadius: 12, padding: "4px 14px" }}>07:30</span>
              <button type="button" style={chip(true)} disabled={busy || !done.gmail} onClick={sweep}>{busy ? "Reading your mail…" : data.setup.synced ? "Sweep again" : "Start my first sweep"}</button>
            </div>
          </div>)}
        </section>
        <section style={{ flex: "2 1 340px", minWidth: 0, background: "#E8E8E3", color: "#0C0C10", borderRadius: 24, padding: 28 }}>
          <div className="mono" style={{ color: "#3F3F46" }}>{data.setup.synced ? "First sweep" : "Before the first sweep"}</div>
          <div className="anton" style={{ fontSize: 92, lineHeight: 0.95, marginTop: 10 }}>{(data.setup.messages ?? 0).toLocaleString()}</div>
          <div style={{ fontSize: 15, color: "#3F3F46" }}>emails read, nothing sent</div>
          <div style={{ marginTop: 22 }}>
            {[["Dates and deadlines", counts?.dates], ["Openings in your mail", data.setup.openings], ["Waiting for your reply", counts?.needs], ["Newsletters to read", counts?.reading]].map(([k, v]) => (
              <div key={String(k)} className="between" style={{ borderTop: "1px solid #B9B9B1", padding: "11px 0", fontSize: 15 }}><span>{k}</span><b>{v ?? "—"}</b></div>
            ))}
          </div>
          <div className="mono" style={{ fontSize: 10, color: "#3F3F46", marginTop: 12 }}>Everything is stored on this Mac</div>
        </section>
      </div>
      <div className="between"><Link to="/welcome" className="btn">Back</Link><Link to="/" className={`btn ${done.gmail ? "go" : ""}`}>{done.gmail ? "Go to my desk" : "Skip for now"}</Link></div>
    </Wrap>
  );
}

function Wrap({ children }: { children: any }) {
  return (
    <div style={{ minHeight: "100vh", padding: "28px 32px 56px" }}>
      <div style={{ maxWidth: 1180, margin: "0 auto", display: "flex", flexDirection: "column", gap: 28 }}>
        <div className="between"><Link to="/welcome" className="anton" style={{ fontSize: 22, color: "#F4F4F6", textDecoration: "none" }}>Hermes Desk</Link><span className="mono muted">Takes about 3 minutes · everything stays on your Mac</span></div>
        {children}
      </div>
    </div>
  );
}
