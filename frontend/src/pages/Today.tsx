import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useApi, sender, txt, plural } from "../api";
import { ErrorBox, Loading, useToast } from "../components/ui";

type PlanItem = { kind: string; color: string; title: string; sub: string; mins: number; why: { k: string; v: string }[]; to: string };

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}
const today = () => new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });

export default function Today() {
  const { data, error, loading, reload } = useApi<any>("/api/today");
  if (loading && !data) return <div className="page"><Loading what="Reading your day" /></div>;
  if (error) return <div className="page"><ErrorBox error={error} retry={reload} /></div>;
  if (!data) return null;
  return data.setup.first_run || data.setup.day_one ? <DayOne data={data} reload={reload} /> : <Mission data={data} />;
}

/* ---------------- mission control ---------------- */

function buildPlan(d: any): PlanItem[] {
  const s = d.briefing.sections;
  const out: PlanItem[] = [];
  for (const o of [...(s.opportunities.closing ?? []), ...(s.opportunities.new ?? [])].slice(0, 2))
    out.push({ kind: "Apply", color: "#C8F169", title: `${o.title ?? "Role"}${o.org ? " · " + o.org : ""}`, sub: o.days_left != null ? `Closes in ${Math.round(o.days_left)} days` : "Deadline not stated", mins: 45, to: `/opportunities?id=${o.opportunity_id}`,
      why: s.opportunities.ranked ? [{ k: "Fit", v: `${Math.round(o.fit ?? 0)}, ${o.band}` }, { k: "Eligibility", v: String(o.eligibility).replace("_", " ") }, ...(o.to_verify?.length ? [{ k: "Check", v: txt(o.to_verify) }] : [])] : [{ k: "Note", v: "Add your CV to rank this" }] });
  for (const m of s.priority_mail.slice(0, 2))
    out.push({ kind: "Reply", color: "#FF8A3C", title: m.subject || "(no subject)", sub: sender(m.from), mins: 10, to: "/inbox",
      why: m.why.map((w: string, i: number) => ({ k: i === 0 ? "Why it's high" : "Also", v: w })) });
  for (const dl of s.deadlines.filter((x: any) => x.days_left <= 3).slice(0, 2))
    out.push({ kind: "Deadline", color: "#F3B4FF", title: dl.what, sub: `Due ${dl.due}`, mins: 20, to: "/inbox?hole=dates",
      why: [{ k: "Deadline", v: `${dl.due} · ${Math.round(dl.days_left)} days` }, { k: "Found in", v: "an email" }, { k: "Calendar", v: dl.on_calendar ? "already on it" : "not added yet" }] });
  for (const f of (d.followups_due ?? []).slice(0, 2))
    out.push({ kind: "Follow up", color: "#C9A2D9", title: f.subject, sub: `Waiting ${Math.round(f.waited_hours / 24)} days · they usually reply in ${f.typical_hours} h`, mins: 10, to: `/inbox?thread=${encodeURIComponent(f.thread_id)}`,
      why: [{ k: "Sent", v: f.sent }, { k: "Follow up from", v: f.follow_up_at }, { k: "Why now", v: f.why }] });
  return out;
}

function Mission({ data }: { data: any }) {
  const nav = useNavigate();
  const toast = useToast();
  const [budget, setBudget] = useState(120);
  const [open, setOpen] = useState(0);
  const [q, setQ] = useState("");
  const plan = useMemo(() => buildPlan(data), [data]);
  let used = 0;
  const fits = plan.map((p) => { const f = used + p.mins <= budget; if (f) used += p.mins; return f; });
  const name = data.setup.name;
  const c = data.briefing.counts;
  const iv = data.interviews?.[0];
  const pipe = data.pipeline ?? {};
  const max = Math.max(1, pipe.discovered ?? 0, pipe.saved ?? 0, pipe.applied ?? 0);
  const stats = [
    { label: "Strong matches", n: data.matches?.strong ?? 0, color: "#C8F169", to: "/opportunities",
      sub: data.matches?.ranked ? (data.matches.closing_3d ? `${data.matches.closing_3d} closes in 3 days` : "none closing this week") : "add your CV to rank" },
    { label: "Replies needed", n: data.replies_needed ?? c.priority_mail, color: "#FF8A3C", to: "/inbox", sub: `${plural(data.outbox, "draft")} waiting in your outbox` },
    { label: "Interviews", n: data.interview_count ?? 0, color: "#F3B4FF", to: "/opportunities?tab=tracker", sub: iv ? `${iv.when} · prep pack ready` : "none in the next 2 weeks" },
    { label: "Research leads", n: data.research_leads ?? 0, color: "#8C97FF", to: "/opportunities?tab=research", sub: "All recruitment unconfirmed" },
  ];
  const ask = async () => {
    if (!q.trim()) return;
    toast("Asking Hermes…");
    try { const r = await api("/api/ask", { body: { question: q } }); toast(r.ok ? r.answer.slice(0, 380) : r.error); setQ(""); }
    catch (e: any) { toast(e.message); }
  };
  const nb = data.next_briefing;
  const stages: [string, number, string][] = [
    ["Discovered", pipe.discovered ?? 0, "#5361FF"], ["Saved", pipe.saved ?? 0, "#8C97FF"], ["Applied", pipe.applied ?? 0, "#C8F169"],
    ["Shortlisted", pipe.shortlisted ?? 0, "#FFD84D"], ["Offer", pipe.offer ?? 0, "#F3B4FF"], ["Rejected", pipe.rejected ?? 0, "#52525B"],
  ];

  return (
    <div className="page" style={{ gap: 18 }}>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">{today()}</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>{greeting()}{name ? `, ${name}` : ""}</h1>
        </div>
        <form style={{ display: "flex", gap: 8, alignItems: "center", flex: "0 1 420px" }} onSubmit={(e) => { e.preventDefault(); ask(); }}>
          <label htmlFor="tq" className="sr">Ask Hermes</label>
          <input id="tq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask Hermes anything…" style={{ flex: 1, minWidth: 0, background: "#16161C", border: "1px solid #26262E", borderRadius: 999, padding: "14px 18px", color: "#F4F4F6", font: "14px Inter,sans-serif" }} />
          <button type="button" onClick={() => nav("/you")} aria-label="Your profile" style={{ width: 48, height: 48, borderRadius: "50%", border: 0, background: "#FF8A3C", color: "#0C0C10", fontWeight: 700, cursor: "pointer" }}>{(name || "Y")[0]}</button>
        </form>
      </div>

      <div className="grid">
        {stats.map((s) => (
          <Link key={s.label} to={s.to} className="card" style={{ textDecoration: "none", color: "#F4F4F6" }}>
            <div className="between"><span className="anton" style={{ fontSize: 18 }}>{s.label}</span><span className="dot" style={{ background: s.color }} /></div>
            <div className="anton" style={{ fontSize: 64, marginTop: 14 }}>{s.n}</div>
            <div className="muted" style={{ fontSize: 14, marginTop: 6 }}>{s.sub}</div>
          </Link>
        ))}
      </div>

      <div className="row" style={{ gap: 14 }}>
        <section className="card" style={{ flex: "3 1 520px", minWidth: 0 }}>
          <div className="between">
            <h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Today’s plan</h2>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <span className="mono muted" style={{ marginRight: 4 }}>Time I have</span>
              {[60, 120, 240].map((m) => (
                <button key={m} type="button" onClick={() => setBudget(m)} style={{ border: "1px solid #33333D", borderRadius: 999, minHeight: 40, padding: "0 14px", font: "600 13px Inter,sans-serif", cursor: "pointer", background: budget === m ? "#C8F169" : "transparent", color: budget === m ? "#0C0C10" : "#F4F4F6" }}>{m / 60}h</button>
              ))}
            </div>
          </div>
          {plan.length === 0 ? <p className="muted" style={{ marginTop: 16 }}>Nothing pressing today.</p> : (
            <div style={{ marginTop: 16, display: "flex", flexDirection: "column", gap: 10 }}>
              {plan.map((p, i) => (
                <div key={i} style={{ background: "#0F0F14", border: "1px solid #26262E", borderRadius: 16, padding: "16px 18px", opacity: fits[i] ? 1 : 0.72 }}>
                  <div className="between">
                    <div style={{ display: "flex", gap: 14, alignItems: "center", minWidth: 0 }}>
                      <span className="anton" style={{ fontSize: 28, color: "#6B6B78", width: 22 }}>{i + 1}</span>
                      <span className="mono" style={{ fontSize: 10, padding: "4px 9px", borderRadius: 999, color: "#0C0C10", background: p.color }}>{p.kind}</span>
                      <Link to={p.to} style={{ minWidth: 0, color: "#F4F4F6", textDecoration: "none" }}>
                        <div style={{ fontWeight: 600, fontSize: 15 }}>{p.title}</div>
                        <div className="muted" style={{ fontSize: 13, marginTop: 2 }}>{p.sub}</div>
                      </Link>
                    </div>
                    <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                      <span className="mono soft">{fits[i] ? `${p.mins} min` : "not today"}</span>
                      <button type="button" aria-expanded={open === i} onClick={() => setOpen(open === i ? -1 : i)} style={{ background: "transparent", border: "1px solid #33333D", color: "#F4F4F6", borderRadius: 999, minHeight: 40, padding: "0 14px", font: "500 13px Inter,sans-serif", cursor: "pointer" }}>Why?</button>
                    </div>
                  </div>
                  {open === i && (
                    <div style={{ marginTop: 12, borderTop: "1px dashed #33333D", paddingTop: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(180px,1fr))", gap: 8 }}>
                      {p.why.map((w, j) => <div key={j} style={{ fontSize: 13, color: "#C9C9D1" }}><span className="mono" style={{ fontSize: 10, color: "#8A8A94", display: "block" }}>{w.k}</span>{w.v}</div>)}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
          <p className="mono" style={{ margin: "14px 0 0", color: "#8A8A94" }}>{fits.filter(Boolean).length} of {plan.length} fit in {budget / 60}h · {used} min planned · ranked by fit, urgency and effort</p>
        </section>

        <div style={{ flex: "2 1 320px", minWidth: 0, display: "flex", flexDirection: "column", gap: 14 }}>
          <section style={{ background: "#E8E8E3", color: "#0C0C10", borderRadius: 22, padding: "22px 24px" }}>
            <div className="between"><span className="mono" style={{ color: "#3F3F46" }}>Next briefing · WhatsApp</span><span className="mono" style={{ color: "#3F3F46" }}>{nb ? "scheduled" : "not set up"}</span></div>
            <div className="anton" style={{ fontSize: 112, lineHeight: 0.9, marginTop: 10 }}>07<span className="blink">:</span>30</div>
            <div style={{ fontSize: 13, marginTop: 8, color: "#3F3F46" }}>{nb ? `Silent if nothing new${nb.last_run ? ` · last sent ${String(nb.last_run).slice(0, 16).replace("T", " ")}` : ""}` : "Ask Hermes on WhatsApp to send your briefing every morning at 07:30."}</div>
          </section>
          <Link to="/outbox" className="card" style={{ textDecoration: "none", color: "#F4F4F6", display: "block" }}>
            <div className="between"><span className="anton" style={{ fontSize: 20 }}>Waiting for you</span><span className="mono" style={{ color: "#FF8A3C" }}>{plural(data.waiting_for_you?.length ?? 0, "item")}</span></div>
            <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 10, fontSize: 14 }}>
              {(data.waiting_for_you ?? []).length === 0 && <span className="muted">Nothing to approve.</span>}
              {(data.waiting_for_you ?? []).map((w: any, i: number) => (
                <div key={i} className="between" style={{ gap: 8 }}><span>{w.what}</span><span className="mono" style={{ fontSize: 10, color: w.state === "scheduled" ? "#F3B4FF" : "#C8F169" }}>{w.state}{w.when ? ` · ${w.when.slice(5, 16)}` : ""}</span></div>
              ))}
            </div>
          </Link>
          <SpamRescue initial={data.spam} />
        </div>
      </div>

      <div className="row" style={{ gap: 14 }}>
        <section className="card" style={{ flex: "1 1 420px", minWidth: 0 }}>
          <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Pipeline</h2><span className="mono muted">This season</span></div>
          <div style={{ marginTop: 18, display: "flex", flexDirection: "column", gap: 12 }}>
            {stages.map(([l, n, col]) => (
              <Link key={l} to="/opportunities?tab=tracker" style={{ color: "#F4F4F6", textDecoration: "none" }}>
                <div className="between" style={{ fontSize: 14 }}><span>{l}</span><span>{n}</span></div>
                <div style={{ height: 12, background: "#26262E", borderRadius: 6, marginTop: 6 }}>{n > 0 && <div style={{ width: `${Math.max(4, (n / max) * 100)}%`, height: 12, borderRadius: 6, background: col }} />}</div>
              </Link>
            ))}
          </div>
        </section>
        <section className="card" style={{ flex: "1.3 1 460px", minWidth: 0 }}>
          <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 24 }}>Hermes activity</h2><span className="mono muted">script runs cost no model calls</span></div>
          <div style={{ marginTop: 14, display: "flex", flexDirection: "column" }}>
            {data.activity.length === 0 && <p className="muted">Nothing has run yet.</p>}
            {data.activity.map((a: any, i: number) => (
              <div key={i} style={{ display: "flex", gap: 12, alignItems: "center", padding: "10px 0", borderBottom: i < data.activity.length - 1 ? "1px solid #22222A" : 0, fontSize: 14 }}>
                <span className="mono" style={{ color: "#8A8A94", width: 46 }}>{(a.time || "").slice(11, 16)}</span>
                <ByChip by={a.by} />
                <span style={{ flex: 1 }}>{a.what}{Object.keys(a.details).length ? <span className="dim"> · {Object.entries(a.details).map(([k, v]) => `${k} ${v}`).join(", ")}</span> : null}</span>
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

export function ByChip({ by }: { by: string }) {
  return by === "agent"
    ? <span className="mono" style={{ fontSize: 10, background: "#8C97FF", color: "#0C0C10", padding: "3px 7px", borderRadius: 999 }}>agent</span>
    : <span className="mono" style={{ fontSize: 10, border: "1px solid #33333D", padding: "3px 7px", borderRadius: 999 }}>{by}</span>;
}

/* ---------------- day one ---------------- */

function DayOne({ data, reload }: { data: any; reload: () => void }) {
  const toast = useToast();
  const nav = useNavigate();
  const [busy, setBusy] = useState(false);
  const s = data.briefing.sections;
  const steps = data.setup.steps;
  const name = data.setup.name;
  const sweep = async () => {
    setBusy(true);
    try { const r = await api("/api/sync", { method: "POST" }); toast(r.ok ? `Read ${r.added ?? 0} new emails.` : r.error); reload(); }
    catch (e: any) { toast(e.message); }
    finally { setBusy(false); }
  };
  const tgs: { tag: string; when: string; text: string[]; btns: [string, () => void, boolean][] }[] = [];
  if (!data.setup.synced) {
    tgs.push({ tag: "from Hermes", when: "now", text: steps[0].done ? ["Gmail connected", "ready for my first sweep"] : ["Connect Gmail first", "then I can read ahead for you"],
      btns: steps[0].done ? [[busy ? "Reading…" : "Start my first sweep", sweep, true]] : [["Set me up", () => nav("/setup"), true]] });
  }
  for (const d of s.deadlines.slice(0, 1)) tgs.push({ tag: "from your mail", when: d.due, text: ["Deadline found", `${d.what} due ${d.due}`],
    btns: [["Show the email", () => nav("/inbox?hole=dates"), true]] });
  for (const m of s.priority_mail.slice(0, 1)) tgs.push({ tag: "needs you", when: m.category, text: [`${sender(m.from)} wrote`, m.subject, m.why[0] ?? ""].filter(Boolean),
    btns: [["Read it", () => nav("/inbox"), true]] });
  const reads = (s.reading?.groups ?? []).reduce((n: number, g: any) => n + g.items.length, 0);
  if (reads) tgs.push({ tag: "for later", when: `${reads} reads`, text: ["Your newsletters are split into single reads", "sorted by your topics"],
    btns: [["Yes please", () => nav("/inbox?hole=reading"), true], ["Not now", () => {}, false]] });
  const fill = steps.map((x: any) => (x.done ? "#C8F169" : "#16161C"));

  return (
    <div className="page" style={{ gap: 22 }}>
      <div>
        <div className="mono muted">Day one{data.setup.synced ? ` · ${data.setup.messages} emails read` : ""}</div>
        <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Hi{name ? ` ${name}` : ""}.<br /><span style={{ color: "#C8F169" }}>{data.setup.synced ? "Here’s what I found." : "Let’s get you set up."}</span></h1>
      </div>
      <section style={{ display: "flex", flexDirection: "column", gap: 16 }}>
        {tgs.map((t, i) => (
          <div key={i} className="tg" style={{ transform: `rotate(${[-0.6, 0.5, -0.3, 0.4][i]}deg)`, marginLeft: `${[0, 4, 1, 3][i]}%` }}>
            <div className="between" style={{ fontSize: 11, color: "#5A5348" }}><span>Telegram 0{i + 1} · {t.tag}</span><span>{t.when}</span></div>
            <div style={{ marginTop: 8 }}>{t.text.map((p, j) => <span key={j}>{p} <b>stop</b> </span>)}</div>
            <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
              {t.btns.map(([l, f, solid]) => <button key={l} type="button" className="btn sm" onClick={f} disabled={busy}
                style={solid ? { border: 0, background: "#1A1A1A", color: "#EDE6D3" } : { background: "transparent", border: "1px solid #1A1A1A", color: "#1A1A1A" }}>{l}</button>)}
            </div>
          </div>
        ))}
      </section>

      <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "stretch" }}>
        <section style={{ flex: "1.2 1 420px", minWidth: 0, background: "#16161C", border: "1px solid #26262E", borderRadius: 24, padding: 26, display: "flex", gap: 20, flexWrap: "wrap", alignItems: "center" }}>
          <svg width="210" height="170" viewBox="0 0 210 170" role="img" aria-label={`Hermes with ${data.setup.done} of 6 feathers filled`}>
            {[34, 54, 74, 94, 114, 134].map((y, i) => <rect key={i} x="14" y={y} width="86" height="16" rx="8" fill={fill[i]} stroke="#C8F169" strokeWidth="2" transform={`rotate(${[22, 13, 4, -4, -13, -22][i]} 100 ${y + 8})`} />)}
            <circle cx="150" cy="104" r="48" fill="#5361FF" />
            <path d="M100 98 Q150 30 200 98 Z" fill="#C8F169" />
            <rect x="124" y="110" width="54" height="18" rx="9" fill="#0C0C10" />
            <circle cx="140" cy="119" r="5" fill="#FF8A3C" /><circle cx="162" cy="119" r="5" fill="#FF8A3C" />
          </svg>
          <div style={{ flex: "1 1 220px", minWidth: 0 }}>
            <div className="anton" style={{ fontSize: 26 }}>{data.setup.done} of 6 feathers</div>
            <div className="muted" style={{ fontSize: 14, marginTop: 4 }}>Each one makes me more useful. Only Gmail is required.</div>
            <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 6 }}>
              {steps.map((x: any) => (
                <Link key={x.key} to="/setup" style={{ display: "flex", justifyContent: "space-between", gap: 10, alignItems: "center", borderBottom: "1px solid #22222A", padding: "9px 0", color: "#F4F4F6", fontSize: 14, textDecoration: "none", minHeight: 40 }}>
                  <span style={{ display: "flex", gap: 10, alignItems: "center" }}><span style={{ width: 18, height: 18, borderRadius: "50%", border: "2px solid #C8F169", background: x.done ? "#C8F169" : "transparent" }} />{x.label}</span>
                  <span className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>{x.gain}</span>
                </Link>
              ))}
            </div>
          </div>
        </section>

        <section style={{ flex: "1 1 340px", minWidth: 0, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(150px,1fr))", gap: 12 }}>
          <Link to="/opportunities" style={{ textDecoration: "none", color: "#F4F4F6", border: "2px dashed #33333D", borderRadius: 20, padding: 18, display: "flex", flexDirection: "column", gap: 8 }}>
            <span className="anton" style={{ fontSize: 40, color: "#8C97FF" }}>{data.setup.openings}</span><span style={{ fontWeight: 600 }}>Openings so far</span>
            <span className="muted" style={{ fontSize: 13 }}>From your mail. Watch a company or let me look for labs to see more.</span>
          </Link>
          <Link to="/people" style={{ textDecoration: "none", color: "#F4F4F6", border: "2px dashed #33333D", borderRadius: 20, padding: 18, display: "flex", flexDirection: "column", gap: 8 }}>
            <span className="anton" style={{ fontSize: 40, color: "#F3B4FF" }}>{data.setup.people_known}</span><span style={{ fontWeight: 600 }}>People you know</span>
            <span className="muted" style={{ fontSize: 13 }}>People you have actually emailed. Want to see them?</span>
          </Link>
          <div style={{ border: "2px dashed #33333D", borderRadius: 20, padding: 18, display: "flex", flexDirection: "column", gap: 8, gridColumn: "1 / -1" }}>
            <span className="mono muted">Tomorrow</span><span style={{ fontWeight: 600 }}>{data.next_briefing ? "Your briefing at 07:30 on WhatsApp" : "Your first briefing at 07:30 on WhatsApp"}</span>
            <span className="muted" style={{ fontSize: 13 }}>{data.next_briefing ? "If nothing new arrives, I won’t message you." : "Ask Hermes on WhatsApp: “every morning at 7:30, send me my briefing”. If nothing new arrives, I won’t message you."}</span>
          </div>
          {data.setup.synced && <div style={{ gridColumn: "1 / -1" }}><SpamRescue initial={data.spam} /></div>}
        </section>
      </div>
    </div>
  );
}

/* ---------------- rescued from spam ----------------
   Lost-and-found tags for real mail Gmail filed as spam. Only headers were read;
   the person rescues it in Gmail with "Not spam". */
const TAG: Record<string, { label: string; color: string }> = {
  known: { label: "Someone you know", color: "#C8F169" },
  watched: { label: "Company you watch", color: "#8C97FF" },
  keyword: { label: "Matches your search", color: "#FFD84D" },
};
const clock = (ts?: number | null) => (ts ? new Date(ts * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "");

function SpamRescue({ initial }: { initial: any }) {
  const toast = useToast();
  const [spam, setSpam] = useState<any>(initial ?? { items: [], stale: true });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const tried = useRef(false);
  const check = async (quiet = false) => {
    setBusy(true);
    setError("");
    try {
      const r = await api("/api/spam/check", { method: "POST" });
      setSpam(r);
      if (!quiet) toast(r.items.length ? `${plural(r.items.length, "message")} in Spam may be yours` : `Checked ${plural(r.scanned, "message")} in Spam: nothing of yours`);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  };
  useEffect(() => { if (spam?.stale && !tried.current) { tried.current = true; check(true); } }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const dismiss = async (id: string) => {
    await api(`/api/spam/${encodeURIComponent(id)}/dismiss`, { method: "POST" });
    setSpam({ ...spam, items: spam.items.filter((i: any) => i.message_id !== id) });
  };
  const items: any[] = spam?.items ?? [];
  return (
    <section style={{ border: "1.5px dashed #3A3A44", borderRadius: 22, padding: "18px 20px" }}>
      <div className="between" style={{ alignItems: "baseline", gap: 10 }}>
        <span className="anton" style={{ fontSize: 20 }}>Lost &amp; found <span style={{ color: "#8A8A94" }}>· Spam</span></span>
        <button type="button" className="btn sm" disabled={busy} onClick={() => check()}>{busy ? "Checking…" : "Check now"}</button>
      </div>
      <div className="mono" style={{ fontSize: 10, color: "#8A8A94", marginTop: 6 }}>
        Headers only · bodies never read{spam?.last_checked ? ` · checked ${clock(spam.last_checked)} · ${plural(spam.last_scanned ?? 0, "message")}` : ""}
      </div>
      {error && <p style={{ color: "#FF8A3C", fontSize: 13, margin: "10px 0 0" }}>{error}</p>}
      {!busy && !error && spam?.last_checked && items.length === 0 && <p className="muted" style={{ fontSize: 13, margin: "12px 0 0" }}>Nothing of yours in Spam from the last 30 days.</p>}
      <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: items.length ? 14 : 0 }}>
        {items.slice(0, 5).map((i, n) => {
          const t = TAG[i.strength] ?? TAG.keyword;
          const faked = i.auth === "failed";
          return (
            <div key={i.message_id} style={{ position: "relative", background: "#FFE98A", color: "#0C0C10", borderRadius: "6px 14px 14px 6px",
              padding: "12px 14px 12px 34px", transform: `rotate(${n % 2 ? 0.6 : -0.6}deg)`, clipPath: "polygon(14px 0,100% 0,100% 100%,14px 100%,0 50%)" }}>
              <span style={{ position: "absolute", left: 16, top: "50%", width: 9, height: 9, marginTop: -4.5, borderRadius: 9, background: "#0C0C10" }} />
              <div className="between" style={{ gap: 8 }}>
                <span className="chip" style={{ background: faked ? "#FF8A3C" : t.color }}>{faked ? "Sender may be faked" : t.label}</span>
                <span className="mono" style={{ fontSize: 10, color: "#3F3F46" }}>{clock(i.ts)}</span>
              </div>
              <div style={{ fontWeight: 600, fontSize: 14, marginTop: 8 }}>{sender(i.sender)} <span style={{ fontWeight: 400, color: "#3F3F46" }}>{i.sender_email}</span></div>
              <div style={{ fontSize: 13, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{i.subject || "(no subject)"}</div>
              <div className="serif" style={{ fontSize: 15, marginTop: 6, color: "#26262E" }}>{i.reasons.join("; ")}</div>
              <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap" }}>
                <a className="btn sm dark" href={i.gmail_url} target="_blank" rel="noreferrer noopener">Open in Gmail</a>
                <button type="button" className="btn sm" style={{ borderColor: "#0C0C10", color: "#0C0C10" }} onClick={() => dismiss(i.message_id)}>Not mine</button>
              </div>
            </div>
          );
        })}
      </div>
      {items.length > 0 && <p className="dim" style={{ fontSize: 12, margin: "12px 0 0" }}>If it is real, press "Not spam" in Gmail. The next sync reads it like any other mail.</p>}
    </section>
  );
}
