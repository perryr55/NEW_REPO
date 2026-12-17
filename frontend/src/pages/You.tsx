import { useEffect, useState } from "react";
import { api, useApi, txt } from "../api";
import { ErrorBox, Loading, useToast } from "../components/ui";

const PIN = ["#C8F169", "#FF8A3C", "#8C97FF", "#F3B4FF"];
const TILT = [-1.2, 0.8, -0.4, 1.1];

export default function You() {
  const { data, error, loading, reload } = useApi<any>("/api/profile");
  if (loading && !data) return <div className="page"><Loading what="Opening what I know about you" /></div>;
  if (error) return <div className="page"><ErrorBox error={error} retry={reload} /></div>;
  if (!data) return null;
  const p = data.profile;
  const confirmed = (data.facts?.user_confirmed ?? 0) + (data.facts?.source_matched ?? 0);
  return (
    <div className="page" style={{ gap: 18 }}>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">Everything here came from your CV, your mail or you</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>What I know<br />about you</h1>
        </div>
        <div style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 20, padding: "16px 22px", display: "flex", gap: 14, alignItems: "center" }}>
          <span className="anton" style={{ fontSize: 56, color: "#C8F169" }}>{confirmed}</span>
          <span style={{ fontSize: 15 }}>facts checked against a source<br /><span style={{ color: "#FF8A3C" }}>{data.review.length} waiting for you</span></span>
        </div>
      </div>
      <Specimens p={p} review={data.review} reload={reload} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "stretch" }}>
        <Voice s={data.style} />
        <Ticket prefs={p.preferences ?? {}} reload={reload} />
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
        <Memory items={data.memory ?? []} />
        <Drawer cvs={data.cvs ?? []} reload={reload} />
      </div>
      <section className="card between">
        <div><div className="anton" style={{ fontSize: 20 }}>LinkedIn</div>
          <div className="muted" style={{ fontSize: 14, marginTop: 4 }}>{data.linkedin.connected ? `Connected${data.linkedin.name ? " as " + data.linkedin.name : ""} · ${data.linkedin.days_left} days left on the sign-in` : data.linkedin.next}</div>
          {data.linkedin.warning && <div style={{ color: "#FFD84D", fontSize: 13, marginTop: 4 }}>{data.linkedin.warning}</div>}</div>
        <span className="mono" style={{ fontSize: 10, color: data.linkedin.connected ? "#C8F169" : "#A1A1AA" }}>{data.linkedin.connected ? "connected" : "off"}</span>
      </section>
    </div>
  );
}

function Specimens({ p, review, reload }: { p: any; review: any[]; reload: () => void }) {
  const toast = useToast();
  const decide = async (it: any, yes: boolean) => {
    const n = String(it.n);
    const body = it.kind === "conflict" ? { accept: [n + (yes ? "a" : "b")], reject: [] } : yes ? { accept: [n], reject: [] } : { accept: [], reject: [n] };
    try { const r = await api("/api/profile/review", { body }); toast(r.ok ? (yes ? "Kept." : "Set aside.") : r.error); reload(); } catch (e: any) { toast(e.message); }
  };
  const pending = review.slice(0, 2).map((it) => ({ pending: it, quote: it.text.replace(/\s*\(.*\)\s*$/, ""), tags: [] as string[], note: it.kind === "conflict" ? "Your words and your CV disagree" : "Set aside until you confirm", src: "CV" }));
  const shown = [...(p.skills ?? []), ...(p.background ?? [])].slice(0, 4 - pending.length).map((s: any) => ({
    pending: null, quote: (txt(s.evidence?.[0]?.where) || s.label).replace(/^(project|experience|achievement|skills section)\s*[:']\s*/i, "").replace(/'/g, ""), tags: [s.label, ...(s.evidence ?? []).slice(1, 3).map((e: any) => txt(e.where))].filter(Boolean).slice(0, 3) as string[],
    note: `Standard name: ${s.label.toLowerCase()} · ${s.level} · ${s.pieces} piece${s.pieces === 1 ? "" : "s"} of evidence`, src: "CV" }));
  const cards = [...pending, ...shown];
  return (
    <section>
      <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 28 }}>Skill specimens</h2><span className="mono muted">your words, pinned to standard skill names</span></div>
      {cards.length === 0 ? <p className="muted">Add your CV and I will pin your skills here, each with where it came from.</p> : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill,minmax(230px,1fr))", gap: 16, marginTop: 14 }}>
          {cards.map((c, i) => (
            <div key={i} style={{ position: "relative", background: "#F2EFE6", color: "#0C0C10", borderRadius: 4, padding: "26px 20px 20px", boxShadow: "0 10px 0 rgba(0,0,0,.25)", transform: `rotate(${TILT[i % 4]}deg)` }}>
              <span style={{ position: "absolute", top: 10, left: "50%", width: 14, height: 14, marginLeft: -7, borderRadius: "50%", background: PIN[i % 4], boxShadow: "0 2px 0 rgba(0,0,0,.35)" }} />
              <div className="mono" style={{ fontSize: 10, color: "#52525B" }}>Specimen 0{i + 1} · {c.src}</div>
              <div className="serif" style={{ fontSize: 24, lineHeight: 1.15, marginTop: 8 }}>“{c.quote}”</div>
              {c.tags.length > 0 && <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 12, borderTop: "1px solid #C9C9C0", paddingTop: 12 }}>{c.tags.map((t) => <span key={t} className="mono" style={{ fontSize: 10, background: "#0C0C10", color: "#F4F4F6", borderRadius: 999, padding: "4px 8px" }}>{t}</span>)}</div>}
              <div style={{ fontSize: 12, color: "#52525B", marginTop: 10 }}>{c.note}</div>
              {c.pending ? (
                <div style={{ display: "flex", gap: 8, marginTop: 14 }}>
                  <button className="btn sm dark" style={{ color: "#C8F169" }} onClick={() => decide(c.pending, true)}>{c.pending.kind === "conflict" ? "Keep the CV" : "That’s me"}</button>
                  <button className="btn sm" style={{ color: "#0C0C10", borderColor: "#0C0C10" }} onClick={() => decide(c.pending, false)}>{c.pending.kind === "conflict" ? "Keep mine" : "Not quite"}</button>
                </div>
              ) : <div className="mono" style={{ fontSize: 10, color: "#1E7A2E", marginTop: 12 }}>From your evidence</div>}
            </div>
          ))}
        </div>
      )}
      {review.length > 2 && <p className="muted" style={{ fontSize: 13, marginTop: 14 }}>{review.length - 2} more facts wait for you. Answer these two and the next ones appear.</p>}
    </section>
  );
}

function Voice({ s }: { s: any }) {
  if (!s?.enough_data) return (
    <section className="card" style={{ flex: "1.6 1 480px" }}><h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Your voice</h2>
      <p className="muted" style={{ fontSize: 14 }}>{s?.note ?? "Not enough sent mail yet to learn how you write."}</p></section>
  );
  const [lo, hi] = s.sentence_words.typical_range;
  const med = s.sentence_words.median || 15;
  const bars = Array.from({ length: 40 }, (_, i) => { const len = Math.max(3, med + Math.sin(i * 1.9) * (hi - lo) * 0.8 + ((i * 7) % 5) - 2); return { len, usual: len >= lo && len <= hi }; });
  return (
    <section className="card" style={{ flex: "1.6 1 480px", minWidth: 0 }}>
      <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Your voice</h2><span className="mono muted">from {s.emails_read} emails you sent</span></div>
      <div aria-hidden="true" style={{ display: "flex", alignItems: "center", gap: 4, height: 110, marginTop: 18 }}>
        {bars.map((b, i) => <span key={i} style={{ flex: 1, height: `${Math.min(100, b.len * 3)}%`, background: b.usual ? "#C8F169" : "#33333D", borderRadius: 3 }} />)}
      </div>
      <div className="mono" style={{ fontSize: 10, color: "#8A8A94", marginTop: 12 }}>Illustrative · lime bars are your usual sentence length</div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(4,minmax(0,1fr))", gap: 12, marginTop: 16 }}>
        {[["Spelling", txt(s.spelling) || "—"], ["Usual sentence", `About ${Math.round(med)} words`], ["Contractions", s.uses_contractions ? "Often" : "Rare"], ["You sign off", s.signoff_formal ?? "—"]].map(([k, v], i) => (
          <div key={k}><div className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>{k}</div><div className={i === 3 ? "serif" : ""} style={{ fontSize: i === 3 ? 20 : 15, marginTop: 4 }}>{v}</div></div>
        ))}
      </div>
    </section>
  );
}

function Ticket({ prefs, reload }: { prefs: any; reload: () => void }) {
  const toast = useToast();
  const init = () => ({ availability: txt(prefs.availability), locations: txt(prefs.locations), target_roles: txt(prefs.target_roles),
    min_stipend_inr_month: prefs.min_stipend_inr_month != null ? String(prefs.min_stipend_inr_month) : "", remote_ok: !!prefs.remote_ok });
  const [f, setF] = useState(init);
  const [edit, setEdit] = useState(false);
  useEffect(() => setF(init()), [JSON.stringify(prefs)]); // eslint-disable-line react-hooks/exhaustive-deps
  const list = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);
  const save = async () => {
    const preferences: any = { target_roles: list(f.target_roles), locations: list(f.locations), remote_ok: f.remote_ok };
    if (f.availability.trim()) preferences.availability = f.availability.trim();
    if (f.min_stipend_inr_month.trim()) preferences.min_stipend_inr_month = Number(f.min_stipend_inr_month);
    try { const r = await api("/api/profile/update", { body: { fields: { preferences } } }); toast(r.ok === false ? r.error : "Saved. Rankings will use this."); setEdit(false); reload(); } catch (e: any) { toast(e.message); }
  };
  const headline = txt(prefs.availability) || "Your next role";
  const rows: [string, string, keyof ReturnType<typeof init>][] = [["When", txt(prefs.availability) || "not set", "availability"], ["Where", `${prefs.remote_ok ? "Remote · " : ""}${txt(prefs.locations) || "anywhere"}`, "locations"],
    ["Kinds", txt(prefs.target_roles) || "any", "target_roles"], ["Minimum stipend", prefs.min_stipend_inr_month ? `₹${Number(prefs.min_stipend_inr_month).toLocaleString("en-IN")}/month` : "Not set", "min_stipend_inr_month"]];
  return (
    <section style={{ flex: "1 1 380px", minWidth: 0, display: "flex", background: "#FFD84D", color: "#0C0C10", borderRadius: 22, overflow: "hidden" }}>
      <div style={{ flex: 1, padding: "20px 22px" }}>
        <div className="mono" style={{ fontSize: 10 }}>Admit one · what you’re looking for</div>
        <div className="anton" style={{ fontSize: 44, marginTop: 8 }}>{headline}</div>
        {rows.map(([k, v, key]) => (
          <div key={k} className="between" style={{ borderTop: "1px solid #B89A20", padding: "8px 0", fontSize: 15 }}>
            <span>{k}</span>
            {edit ? <input aria-label={k} value={String(f[key])} onChange={(e) => setF({ ...f, [key]: e.target.value })} placeholder={key === "availability" ? "May-July 2027" : key === "min_stipend_inr_month" ? "40000" : "comma separated"}
              style={{ flex: "0 1 60%", background: "#FFF3B8", border: "1px solid #B89A20", borderRadius: 8, padding: "6px 8px", font: "14px Inter,sans-serif", textAlign: "right" }} /> : <b style={{ textAlign: "right" }}>{v}</b>}
          </div>
        ))}
        {edit && <div style={{ display: "flex", gap: 8, marginTop: 10, alignItems: "center", flexWrap: "wrap" }}>
          <label style={{ fontSize: 13, display: "flex", gap: 6, alignItems: "center" }}><input type="checkbox" checked={f.remote_ok} onChange={(e) => setF({ ...f, remote_ok: e.target.checked })} />Remote is fine</label>
          <button className="btn sm dark" onClick={save}>Save</button><button className="btn sm" style={{ color: "#0C0C10", borderColor: "#0C0C10" }} onClick={() => { setF(init()); setEdit(false); }}>Cancel</button></div>}
      </div>
      <button type="button" onClick={() => setEdit(!edit)} style={{ flex: "0 0 58px", borderLeft: "3px dashed #0C0C10", background: "transparent", cursor: "pointer", display: "flex", alignItems: "center", justifyContent: "center" }}>
        <span className="mono" style={{ writingMode: "vertical-rl", fontSize: 10 }}>{edit ? "Editing" : "Edit any line"}</span>
      </button>
    </section>
  );
}

function Memory({ items }: { items: any[] }) {
  const toast = useToast();
  const [gone, setGone] = useState<string[]>([]);
  const forget = async (t: string) => {
    try { const r = await api("/api/ask", { body: { question: `Remove this entry from your memory, exactly: "${t}". Reply only with done or not found.` } }); toast(r.ok ? `Hermes: ${r.answer.slice(0, 120)}` : r.error); if (r.ok) setGone([...gone, t]); } catch (e: any) { toast(e.message); }
  };
  const shown = items.filter((m) => !gone.includes(m.text));
  return (
    <section className="card" style={{ flex: "1.5 1 460px", minWidth: 0 }}>
      <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Things I remember</h2><span className="mono muted">Hermes memory · yours to edit</span></div>
      <div style={{ marginTop: 10 }}>
        {shown.length === 0 && <p className="muted" style={{ fontSize: 14 }}>Hermes has nothing in its memory files yet. Tell it on WhatsApp, e.g. “remember that I prefer short replies”.</p>}
        {shown.map((m, i) => (
          <div key={i} className="between" style={{ borderTop: i ? "1px solid #22222A" : 0, padding: "12px 0", fontSize: 15 }}>
            <span style={{ flex: "1 1 300px" }}>{m.text}</span>
            <button className="btn sm" onClick={() => forget(m.text)}>Forget</button>
          </div>
        ))}
      </div>
    </section>
  );
}

function Drawer({ cvs, reload }: { cvs: any[]; reload: () => void }) {
  const toast = useToast();
  const [path, setPath] = useState("~/Documents/CV.pdf");
  const [open, setOpen] = useState(cvs.length === 0);
  const [busy, setBusy] = useState(false);
  const read = async () => {
    setBusy(true);
    try { const r = await api("/api/ask", { body: { question: `${cvs.length ? "Update" : "Build"} my candidate profile from my CV at ${path}. Use load_cv and submit_cv_extraction; only facts from the file. Tell me what needs my review.` } }); toast(r.ok ? "Hermes read your CV." : r.error); reload(); }
    catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  return (
    <section className="card" style={{ flex: "1 1 340px", minWidth: 0 }}>
      <h2 className="anton" style={{ margin: 0, fontSize: 24 }}>CV drawer</h2>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 14 }}>
        {cvs.map((c, i) => (
          <div key={c.id} style={{ background: "#0F0F14", border: `1px solid ${i === 0 ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: "14px 16px" }}>
            <div className="between"><b>{c.filename ?? `CV ${c.id}`}</b>{i === 0 && <span className="mono" style={{ fontSize: 10, color: "#C8F169" }}>newest</span>}</div>
            <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>Loaded {new Date(c.loaded * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })} · {c.facts} facts</div>
          </div>
        ))}
        {open ? (
          <div style={{ border: "2px dashed #33333D", borderRadius: 16, padding: 14 }}>
            <label className="mono muted" htmlFor="cvp">Path to your CV (Downloads, Documents or Desktop)</label>
            <input id="cvp" className="input" style={{ marginTop: 8 }} value={path} onChange={(e) => setPath(e.target.value)} />
            <button className="btn go" style={{ marginTop: 10 }} disabled={busy} onClick={read}>{busy ? "Reading…" : cvs.length ? "Read the newer CV" : "Read my CV"}</button>
          </div>
        ) : <button type="button" onClick={() => setOpen(true)} style={{ border: "2px dashed #33333D", borderRadius: 16, padding: 18, background: "transparent", color: "#C9C9D1", cursor: "pointer", font: "15px Inter,sans-serif" }}>Add a newer CV</button>}
      </div>
    </section>
  );
}
