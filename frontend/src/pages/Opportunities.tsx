import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, useApi, txt, sender } from "../api";
import { Empty, ErrorBox, Loading, useToast } from "../components/ui";
import { CvPick } from "../components/CvVault";

const TABS = [["radar", "Radar"], ["research", "Research leads"], ["tracker", "Tracker"], ["watching", "Watching"]] as const;
const fitColor = (f: number) => (f >= 70 ? "#C8F169" : f >= 50 ? "#8C97FF" : "#C9C9D1");
const eligColor = (e: string) => (e === "eligible" ? "#C8F169" : e === "ineligible" ? "#FF8A3C" : "#FFD84D");
const SRC: Record<string, string> = { email: "Your mail", web: "Career page", greenhouse: "Job board", lever: "Job board", ashby: "Job board", ats: "Job board" };

export default function Opportunities() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") || "radar";
  return (
    <div className="page" style={{ gap: 18 }}>
      <nav aria-label="Opportunities" style={{ display: "flex", flexWrap: "wrap", gap: 4, background: "#16161C", border: "1px solid #26262E", borderRadius: 999, padding: 4, alignSelf: "flex-start" }}>
        {TABS.map(([k, l]) => (
          <button key={k} type="button" onClick={() => setParams({ tab: k })} aria-current={tab === k}
            style={{ border: 0, cursor: "pointer", fontSize: 13, fontWeight: tab === k ? 600 : 500, padding: "9px 16px", borderRadius: 999, background: tab === k ? "#F4F4F6" : "transparent", color: tab === k ? "#0C0C10" : "#C9C9D1" }}>{l}</button>
        ))}
      </nav>
      {tab === "radar" && <Radar />}
      {tab === "research" && <Research />}
      {tab === "tracker" && <Tracker />}
      {tab === "watching" && <Watching />}
    </div>
  );
}

const Kicker = ({ children, color = "#A1A1AA" }: { children: any; color?: string }) => <div className="mono" style={{ color }}>{children}</div>;
const Bar = ({ v, c, h = 8 }: { v: number; c: string; h?: number }) => (
  <div style={{ height: h, background: "#26262E", borderRadius: h / 2, marginTop: 6 }}><div style={{ height: h, borderRadius: h / 2, width: `${Math.max(0, Math.min(100, v))}%`, background: c }} /></div>
);

/* ================= Radar ================= */

function Radar() {
  const [params, setParams] = useSearchParams();
  const [all, setAll] = useState(false);
  const [explore, setExplore] = useState(35);
  const [lane, setLane] = useState(0);
  const { data, error, loading, reload } = useApi<any>(`/api/opportunities${all ? "?all=1" : ""}`);
  const sel = params.get("id");
  const items: any[] = data?.items ?? [];
  const leads: any[] = data?.leads ?? [];
  const ranked = useMemo(() => {
    if (!data?.ranked) return items;
    const w = explore / 100;
    const score = (o: any) => {
      const c = o.components || {};
      const now = ((c.skills ?? 0.5) + (c.evidence ?? 0.5)) / 2, next = ((c.interest ?? 0.5) + (c.preferences ?? 0.5)) / 2;
      return (1 - w) * now + w * next;
    };
    return [...items].sort((a, b) => score(b) - score(a));
  }, [items, explore, data?.ranked]);
  const lanes = [
    { label: "All", color: "#C8F169", fg: "#0C0C10", rows: ranked },
    { label: "Advertised", color: "#5361FF", fg: "#F4F4F6", rows: ranked.filter((o) => o.lane === "advertised") },
    { label: "Research openings", color: "#F3B4FF", fg: "#0C0C10", rows: ranked.filter((o) => o.lane === "research") },
    { label: "Leads", color: "#8C97FF", fg: "#0C0C10", rows: [] as any[] },
  ];
  useEffect(() => { if (!sel && lanes[lane].rows[0]) setParams({ tab: "radar", id: lanes[lane].rows[0].opportunity_id }, { replace: true }); }, [data, lane]); // eslint-disable-line react-hooks/exhaustive-deps
  if (loading && !data) return <Loading what="Ranking openings" />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  const L = lanes[lane];
  const next = (o: any) => ({ none: "Review", applied: "Wait for news", shortlisted: "Prepare", offer: "Decide", rejected: "—" } as any)[o.application_status] ?? "Review";

  return (
    <>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <Kicker>Found in mail, career pages and job boards</Kicker>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Opportunity radar</h1>
        </div>
        {data.ranked && (
          <div style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 16, padding: "14px 18px", minWidth: 300 }}>
            <label htmlFor="explore" className="mono muted" style={{ display: "flex", justifyContent: "space-between" }}><span>What I can do now</span><span>What I want next</span></label>
            <input id="explore" type="range" min={0} max={100} value={explore} onChange={(e) => setExplore(+e.target.value)} style={{ width: "100%", accentColor: "#C8F169", marginTop: 10 }} />
            <div style={{ fontSize: 12, color: "#8A8A94", marginTop: 4 }}>Explore weight {(explore / 100).toFixed(2)} · eligibility is always a hard filter</div>
          </div>
        )}
      </div>
      {!data.ranked && (
        <div className="slip" style={{ maxWidth: 640 }}><b>Not ranked yet.</b> Add your CV so Hermes can check eligibility and fit against what you have actually done.
          <div style={{ marginTop: 10 }}><Link className="btn sm dark" to="/you">Add my CV</Link></div></div>
      )}
      <div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", paddingLeft: 14 }} role="tablist">
          {lanes.map((l, i) => (
            <button key={l.label} type="button" role="tab" aria-selected={i === lane} onClick={() => setLane(i)} className="serif"
              style={{ border: 0, cursor: "pointer", fontSize: 19, borderRadius: "14px 14px 0 0", padding: `11px 20px ${i === lane ? 20 : 11}px`, minHeight: 46, background: l.color, color: l.fg, textDecoration: i === lane ? "underline" : "none" }}>
              {l.label} <span style={{ fontFamily: "'JetBrains Mono',monospace", fontStyle: "normal", fontSize: 12 }}>{i === 3 ? leads.length : l.rows.length}</span></button>
          ))}
        </div>
        <div className="card" style={{ borderRadius: "0 22px 22px 22px", padding: "8px 10px", overflowX: "auto", borderTop: `4px solid ${L.color}` }}>
          {lane === 3 ? (
            leads.length === 0 ? <p className="muted" style={{ padding: 14 }}>No research leads yet. Search papers on the Research leads tab.</p> : (
              <table className="t"><thead><tr><th style={{ width: "40%" }}>Researcher</th><th>Topic</th><th>Matching papers</th><th>Next step</th></tr></thead>
                <tbody>{leads.map((r) => (
                  <tr key={r.author_id}><td><Link to={`/opportunities?tab=research&author=${r.author_id}`} style={{ color: "#F4F4F6", textDecoration: "none" }}><b>{r.name}</b><span className="muted" style={{ display: "block", fontSize: 13 }}>{r.institution ?? "Institution not listed"}</span></Link></td>
                    <td className="soft">{r.topic}</td><td>{r.works?.length ?? 0}</td><td><Link to={`/opportunities?tab=research&author=${r.author_id}`} style={{ fontSize: 13 }}>Check alignment</Link></td></tr>
                ))}</tbody></table>
            )
          ) : L.rows.length === 0 ? <p className="muted" style={{ padding: 14 }}>Nothing in this drawer yet.</p> : (
            <table className="t">
              <thead><tr><th style={{ width: "30%" }}>Opportunity</th><th style={{ width: "13%" }}>Type</th><th style={{ width: "16%" }}>Found in</th><th style={{ width: "9%" }}>Fit</th><th style={{ width: "12%" }}>Eligibility</th><th style={{ width: "9%" }}>Closes</th><th style={{ width: "11%" }}>Next step</th></tr></thead>
              <tbody>
                {L.rows.map((o) => (
                  <tr key={o.opportunity_id} style={{ background: sel === o.opportunity_id ? "#1D1D25" : "transparent" }}>
                    <td><button type="button" className="rowbtn" style={{ minHeight: 44 }} onClick={() => setParams({ tab: "radar", id: o.opportunity_id })}><span style={{ display: "block", fontWeight: 600 }}>{o.title || "Untitled role"}</span><span style={{ display: "block", color: "#A1A1AA", fontSize: 13, marginTop: 2 }}>{o.org ?? "Organisation not stated"}</span></button></td>
                    <td><span className="mono" style={{ fontSize: 10, padding: "4px 8px", borderRadius: 999, color: o.lane === "research" ? "#0C0C10" : "#F4F4F6", background: o.lane === "research" ? "#F3B4FF" : "#5361FF" }}>{o.lane === "research" ? "Research" : "Advertised"}</span></td>
                    <td className="soft">{[...new Set((o.sources ?? []).map((s: string) => SRC[s] ?? s))].join(" · ") || "—"}</td>
                    <td>{data.ranked ? <span className="anton" style={{ fontSize: 22, color: fitColor(o.fit) }}>{o.fit}</span> : <span className="dim">—</span>}</td>
                    <td style={{ color: data.ranked ? eligColor(o.eligibility) : "#8A8A94" }}>{data.ranked ? String(o.eligibility).replace("_", " ") : "not checked"}</td>
                    <td>{o.days_left != null ? `${Math.round(o.days_left)}d` : "—"}</td>
                    <td><span style={{ fontSize: 13, color: "#C8F169" }}>{next(o)}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data.ranked && lane !== 3 && <div className="between" style={{ padding: "10px 14px" }}><span className="dim" style={{ fontSize: 12 }}>{data.hidden_ineligible ? `${data.hidden_ineligible} hidden: a stated rule rules you out.` : "Fit is a heuristic; check the posting."}</span><button className="btn sm" onClick={() => setAll(!all)}>{all ? "Hide ineligible" : "Show everything"}</button></div>}
        </div>
      </div>
      {sel && lane !== 3 && <Dossier id={sel} ranked={data.ranked} reload={reload} />}
    </>
  );
}

function Dossier({ id, ranked, reload }: { id: string; ranked: boolean; reload: () => void }) {
  const { data, error, loading } = useApi<any>(`/api/opportunities/${encodeURIComponent(id)}`);
  const toast = useToast();
  const d = data?.detail, m = data?.match;
  const { data: ppl } = useApi<any>(d?.org ? `/api/people?q=${encodeURIComponent(d.org)}` : null);
  if (loading) return <Loading what="Opening the dossier" />;
  if (error) return <ErrorBox error={error} />;
  if (!d) return null;
  const W: Record<string, [string, number, string]> = { skills: ["Skills", 0.45, "#C8F169"], evidence: ["Evidence", 0.25, "#8C97FF"], interest: ["Interest", 0.15, "#F3B4FF"], preferences: ["Preferences", 0.15, "#FFD84D"] };
  const comps = m?.component_scores ?? {};
  const sources: { k: string; q: string }[] = [];
  for (const mm of d.mentions ?? []) for (const q of Object.values(mm.untrusted_data?.evidence ?? {})) if (q) sources.push({ k: `${SRC[mm.source] ?? mm.source} · ${mm.date}`, q: String(q).slice(0, 180) });
  for (const w of d.web_sources ?? []) for (const [f, v] of Object.entries<any>(w.untrusted_quotes ?? {})) if (v?.quote && f !== "apply_url") sources.push({ k: `${w.kind === "ats" ? "Job board" : "Career page"} · ${w.fetched}`, q: v.quote });
  const people = (ppl?.people ?? []).filter((p: any) => p.org && d.org && d.org.toLowerCase().includes(p.org.split(".")[0].toLowerCase()));
  const act = async (path: string, body: any, msg: string) => {
    try { const r = await api(path, { body }); toast(r.ok === false ? r.error : msg); reload(); } catch (e: any) { toast(e.message); }
  };
  return (
    <section style={{ display: "flex", flexWrap: "wrap", gap: 14 }}>
      <div className="card" style={{ flex: "3 1 520px", minWidth: 0 }}>
        <div className="between" style={{ alignItems: "flex-start" }}>
          <div>
            <Kicker>Dossier · why am I seeing this?</Kicker>
            <h2 className="serif" style={{ margin: "8px 0 0", fontSize: 44, lineHeight: 1 }}>{d.title || "Untitled role"}</h2>
            <div className="soft" style={{ marginTop: 4 }}>{d.org ?? "Organisation not stated"}</div>
          </div>
          {m && <div style={{ textAlign: "right" }}><div className="anton" style={{ fontSize: 72, color: fitColor(m.fit) }}>{m.fit}</div><div className="mono muted">fit · {m.band}</div></div>}
        </div>
        {!ranked || !m ? <p className="muted" style={{ marginTop: 16 }}>Add your CV to see how this scores for you.</p> : (
          <div style={{ marginTop: 20, display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(230px,1fr))", gap: 22 }}>
            <div>
              <div className="mono" style={{ color: "#8A8A94" }}>What makes the score</div>
              {Object.entries(W).map(([k, [l, w, c]]) => {
                const v = comps[k] == null ? null : Math.round(comps[k] * 100);
                return <div key={k} style={{ marginTop: 12 }}><div className="between" style={{ fontSize: 13 }}><span>{l}</span><span className="muted">{v ?? "no data"} · weight {String(w).slice(1)}</span></div><Bar v={v ?? 0} c={c} /></div>;
              })}
              <div className="mono" style={{ color: "#8A8A94", marginTop: 18 }}>Rules it states</div>
              {!(m.eligibility.criteria ?? []).some((c: any) => c.state !== "not_stated") && <p className="muted" style={{ fontSize: 13, marginTop: 8 }}>The posting states no eligibility rules.</p>}
              {(m.eligibility.criteria ?? []).filter((c: any) => c.state !== "not_stated").slice(0, 5).map((c: any, i: number) => (
                <div key={i} className="between" style={{ fontSize: 13, marginTop: 8 }}><span>{c.criterion}</span><span className="mono" style={{ fontSize: 10, color: c.state === "pass" ? "#C8F169" : c.state === "fail" ? "#FF8A3C" : "#FFD84D" }}>{c.state}</span></div>
              ))}
            </div>
            <div>
              <div className="mono" style={{ color: "#8A8A94" }}>Gaps and what they mean</div>
              {[...(m.skills.missing_required ?? []).map((g: any) => ({ k: txt(g.skill ?? g), v: "The posting requires it and your profile shows no evidence yet.", tag: "required" })),
                ...(m.skills.missing_other ?? []).slice(0, 2).map((g: any) => ({ k: txt(g.skill ?? g), v: "Listed as nice to have. No evidence yet.", tag: "desirable" }))].slice(0, 4).map((g, i) => (
                <div key={i} style={{ marginTop: 12, background: "#0F0F14", border: "1px solid #26262E", borderRadius: 12, padding: "12px 14px" }}>
                  <div className="between"><span style={{ fontWeight: 600, fontSize: 14 }}>{g.k}</span><span className="mono" style={{ color: "#C8F169" }}>{g.tag}</span></div>
                  <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>{g.v}</div>
                </div>
              ))}
              {!(m.skills.missing_required ?? []).length && !(m.skills.missing_other ?? []).length && <p className="muted" style={{ fontSize: 13, marginTop: 12 }}>No skill gaps found in what the posting states.</p>}
            </div>
          </div>
        )}
      </div>
      <div style={{ flex: "2 1 320px", minWidth: 0, display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ background: "#FFE98A", color: "#0C0C10", padding: "20px 22px", transform: "rotate(.8deg)" }}>
          <div className="between"><span className="anton" style={{ fontSize: 24 }}>Source slips</span><span className="mono" style={{ fontSize: 10 }}>{(d.mentions?.length ?? 0) + (d.web_sources?.length ?? 0)} sources merged</span></div>
          {sources.length === 0 && <p style={{ fontSize: 13 }}>No quotes stored for this opening.</p>}
          {sources.slice(0, 3).map((s, i) => (
            <div key={i} style={{ borderTop: "1px dashed #0C0C10", marginTop: 12, paddingTop: 10 }}><div className="mono" style={{ fontSize: 10, color: "#3F3F46" }}>{s.k}</div><div className="serif" style={{ fontSize: 19, lineHeight: 1.2, marginTop: 4 }}>“{s.q}”</div></div>
          ))}
        </div>
        <div className="card">
          <div className="mono" style={{ color: "#8A8A94" }}>People · evidence only</div>
          <div style={{ marginTop: 10, fontSize: 14, lineHeight: 1.5 }}>
            {people.length ? people.slice(0, 2).map((p: any) => <div key={p.email}><b>{p.name || p.email}</b> · {p.relationship}, {p.sent + p.received} emails{p.last_contact ? `, last ${p.last_contact.slice(0, 10)}` : ""}</div>)
              : "No one at this organisation in your mail or contacts."}
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16 }}>
            {d.application_status === "none"
              ? <button className="btn go" onClick={() => act(`/api/applications/${id}/stage`, { stage: "saved" }, "Saved to your tracker.")}>Save to tracker</button>
              : <Link className="btn go" to="/opportunities?tab=tracker">Open in tracker</Link>}
            {d.org && <button className="btn" onClick={() => act("/api/watchlist", { name: d.org, url: d.web_sources?.[0]?.url ?? "" }, `Watching ${d.org}.`)}>Watch page</button>}
            <button className="btn" onClick={() => act(`/api/applications/${id}/stage`, { stage: "not_interested" }, "Noted. It will rank lower.")}>Not for me</button>
          </div>
          <div style={{ marginTop: 14 }}><CvPick oppId={id} /></div>
        </div>
      </div>
    </section>
  );
}

/* ================= Research leads ================= */

function Research() {
  const [params, setParams] = useSearchParams();
  const author = params.get("author");
  const [topic, setTopic] = useState("");
  const [insts, setInsts] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const search = async () => {
    setBusy(true); setRes(null);
    try { setRes(await api(`/api/research?topic=${encodeURIComponent(topic)}&institutions=${encodeURIComponent(insts)}`)); }
    catch (e: any) { setRes({ ok: false, error: e.message }); }
    finally { setBusy(false); }
  };
  return (
    <>
      <section className="card" style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
        <div style={{ flex: "2 1 260px" }}><label className="mono muted" htmlFor="rt">Research topic</label><input id="rt" className="input" style={{ marginTop: 6 }} value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="graph neural networks for power systems" /></div>
        <div style={{ flex: "1 1 220px" }}><label className="mono muted" htmlFor="ri">Institutions (optional)</label><input id="ri" className="input" style={{ marginTop: 6 }} value={insts} onChange={(e) => setInsts(e.target.value)} placeholder="IIT Kharagpur, IISc Bangalore" /></div>
        <button className="btn go" disabled={busy || topic.trim().length < 3} onClick={search}>{busy ? "Searching OpenAlex…" : "Find researchers"}</button>
      </section>
      {res && !res.ok && <ErrorBox error={`${res.error}${res.next ? " " + res.next : ""}`} />}
      {res?.ok && (
        <section className="card">
          <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Researchers on “{res.topic}”</h2><span className="mono" style={{ color: "#8A8A94" }}>OpenAlex · recent papers</span></div>
          <p className="muted" style={{ fontSize: 13 }}>{res.note}</p>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 12, marginTop: 10 }}>
            {res.authors.map((a: any) => (
              <button key={a.author_id} type="button" onClick={() => setParams({ tab: "research", author: a.author_id })} style={{ textAlign: "left", cursor: "pointer", background: "#0F0F14", border: `1px solid ${author === a.author_id ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: 16, color: "#F4F4F6" }}>
                <div className="mono" style={{ fontSize: 10, color: "#8C97FF" }}>{a.matching_works} matching papers</div>
                <div className="serif" style={{ fontSize: 24, marginTop: 6 }}>{a.name}</div>
                <div className="muted" style={{ fontSize: 13, marginTop: 4 }}>{a.institution ?? "Institution not listed"}</div>
                <div className="dim" style={{ fontSize: 12, marginTop: 8 }}>{a.works[0]?.title}</div>
              </button>
            ))}
          </div>
        </section>
      )}
      {author ? <Lead authorId={author} /> : !res && <Empty title="Find a lab whose recent work fits yours">Search a topic. Hermes ranks researchers by recent matching papers, then checks honestly how their work lines up with what you have actually done. It never guesses an email address.</Empty>}
    </>
  );
}

function Lead({ authorId }: { authorId: string }) {
  const { data, error, loading } = useApi<any>(`/api/research/${encodeURIComponent(authorId)}`);
  const toast = useToast();
  const [email, setEmail] = useState("");
  const [askEmail, setAskEmail] = useState(false);
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  if (loading) return <Loading what="Reading their recent papers" />;
  if (error) return <ErrorBox error={error} />;
  if (!data?.ok) return <ErrorBox error={data?.error ?? "Could not check this researcher."} />;
  const a = data.author;
  const verdictColor = data.verdict === "strong" ? "#C8F169" : data.verdict === "some" ? "#FFD84D" : "#FF8A3C";
  const years = Object.keys(data.topics_by_year ?? {}).slice(-5);
  const topics: string[] = [...new Set(years.flatMap((y) => Object.keys(data.topics_by_year[y])))].slice(0, 4) as string[];
  const tColors = ["#5361FF", "#C8F169", "#F3B4FF", "#3F3F4A"];
  const partLabel: Record<string, [string, string]> = { shared_themes: ["Shared themes", "#C8F169"], recent_matches: ["Recent matching papers", "#8C97FF"], your_evidence: ["Your evidence depth", "#F3B4FF"], closeness_in_meaning: ["Closeness in meaning", "#FFD84D"] };
  const prepare = async () => {
    if (!email.trim()) { setAskEmail(true); return; }
    setBusy(true);
    try {
      const add = await api("/api/people", { body: { email, name: a.name, org: a.institution ?? "", role: "Researcher" } });
      if (add.ok === false) { toast(add.error); return; }
      const r = await api("/api/ask", { body: { question: `Use the research-outreach skill. Call outreach_pack(kind="research_enquiry", to_email="${email.trim()}", scholar_id="${authorId}"), write the enquiry from its facts only, save it with draft_email, then show me the text.` } });
      if (r.ok) { setDraft(r.answer); toast("Drafted. It waits in your outbox for approval."); } else toast(r.error);
    } catch (e: any) { toast(e.message); }
    finally { setBusy(false); }
  };
  return (
    <>
      <div className="between" style={{ alignItems: "flex-start", gap: 20 }}>
        <div style={{ minWidth: 0 }}>
          <Kicker color="#8C97FF">Research lead · speculative · from OpenAlex</Kicker>
          <h1 className="serif" style={{ margin: "6px 0 0", fontSize: 76, lineHeight: 1 }}>{a.name}</h1>
          <div className="soft" style={{ marginTop: 6, fontSize: 16 }}>{a.institution ?? "Institution not listed"}{a.works_count ? ` · ${a.works_count} works` : ""}</div>
        </div>
        <div style={{ display: "flex", gap: 16, alignItems: "center", flexWrap: "wrap" }}>
          <div style={{ width: 120, height: 120, borderRadius: "50%", border: "3px solid #FF8A3C", color: "#FF8A3C", display: "flex", alignItems: "center", justifyContent: "center", textAlign: "center", transform: "rotate(-10deg)" }}><span className="mono" style={{ fontSize: 11, lineHeight: 1.5 }}>Recruitment<br />unconfirmed</span></div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <button className="btn go" disabled={busy} onClick={prepare}>{busy ? "Preparing…" : "Prepare enquiry"}</button>
            {askEmail && <input className="input" style={{ padding: "10px 12px" }} value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email from the institute page" aria-label="Professor's email" />}
          </div>
        </div>
      </div>
      <div className="card" style={{ padding: "16px 20px", display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <span className="mono" style={{ color: "#8A8A94", marginRight: 6 }}>How Hermes found it</span>
        {[["1 · your topic", "#33333D"], ["2 · OpenAlex works", "#33333D"], ["3 · author", "#33333D"], ["4 · recent abstracts", "#33333D"], ["5 · no recruiting signal checked", "#FF8A3C"], ["6 · email from you only", "#C8F169"]].map(([l, c], i, arr) => (
          <span key={l} style={{ display: "contents" }}><span className="mono" style={{ fontSize: 10, border: `1px solid ${c}`, color: c === "#33333D" ? "#F4F4F6" : c, borderRadius: 999, padding: "6px 10px" }}>{l}</span>{i < arr.length - 1 && <span style={{ color: "#52525B" }}>→</span>}</span>
        ))}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14 }}>
        <section className="card" style={{ flex: "1 1 320px", minWidth: 0 }}>
          <h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Alignment</h2>
          <div className="anton" style={{ fontSize: 76, color: verdictColor, marginTop: 10 }}>{data.score}</div>
          <div className="mono" style={{ color: verdictColor }}>{data.verdict}</div>
          <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 12 }}>
            {Object.entries<number>(data.parts).map(([k, v]) => <div key={k}><div className="between" style={{ fontSize: 13 }}><span>{partLabel[k]?.[0] ?? k}</span><span className="muted">{v}</span></div><Bar v={v} c={partLabel[k]?.[1] ?? "#C8F169"} /></div>)}
          </div>
          <p className="muted" style={{ fontSize: 13, lineHeight: 1.5, margin: "16px 0 0" }}>{data.note} A high match says nothing about whether they take interns.</p>
        </section>
        <section className="card" style={{ flex: "1.6 1 460px", minWidth: 0 }}>
          <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Where the research is going</h2><span className="mono" style={{ color: "#8A8A94" }}>OpenAlex topics by year</span></div>
          {years.length === 0 ? <p className="muted">No dated papers.</p> : (<>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 16 }}>
              {topics.map((t, i) => <span key={t} className="serif" style={{ fontSize: 16, background: tColors[i], color: i === 0 || i === 3 ? "#F4F4F6" : "#0C0C10", borderRadius: "10px 10px 0 0", padding: "6px 14px" }}>{t}</span>)}
            </div>
            <div style={{ display: "grid", gridTemplateColumns: `repeat(${years.length},minmax(0,1fr))`, gap: 12, borderTop: "2px solid #26262E", paddingTop: 14 }}>
              {years.map((y) => {
                const tot = Object.values<number>(data.topics_by_year[y]).reduce((a, b) => a + b, 0);
                return <div key={y}><div style={{ height: 220, display: "flex", flexDirection: "column-reverse", gap: 3 }}>
                  {topics.map((t, i) => (data.topics_by_year[y][t] ? <div key={t} title={`${t}: ${data.topics_by_year[y][t]}`} style={{ flex: data.topics_by_year[y][t], background: tColors[i], borderRadius: 4 }} /> : null))}
                  <div style={{ flex: Math.max(0, 6 - tot) }} />
                </div><div className="mono" style={{ textAlign: "center", marginTop: 8, color: y === years[years.length - 1] ? "#C8F169" : "#A1A1AA" }}>{y}</div></div>;
              })}
            </div>
            <p className="muted" style={{ fontSize: 13, margin: "14px 0 0" }}>Bar height is the number of papers that year. An enquiry should lead with recent work.</p>
          </>)}
        </section>
      </div>
      <section className="card">
        <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Recent papers</h2><span className="mono" style={{ color: "#8A8A94" }}>abstracts fetched · matched to your evidence</span></div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(260px,1fr))", gap: 12, marginTop: 14 }}>
          {data.recent_papers.slice(0, 6).map((p: any, i: number) => (
            <a key={i} href={p.doi || undefined} target="_blank" rel="noreferrer" style={{ textDecoration: "none", color: "#F4F4F6", background: "#0F0F14", border: `1px solid ${p.matches.length ? "#C8F169" : "#26262E"}`, borderRadius: 16, padding: 16 }}>
              <div className="mono" style={{ fontSize: 10, color: p.matches.length ? "#C8F169" : "#8A8A94" }}>{p.year}{p.topic ? ` · ${p.topic}` : ""}</div>
              <div className="serif" style={{ fontSize: 22, lineHeight: 1.15, marginTop: 6 }}>{p.title}</div>
              <div className="muted" style={{ fontSize: 13, marginTop: 8 }}>{p.matches.length ? `Matches your ${p.matches.slice(0, 3).join(", ")}` : "Weaker match"}</div>
            </a>
          ))}
        </div>
      </section>
      <section style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
        <article style={{ flex: "3 1 520px", minWidth: 0, background: "#E8E8E3", color: "#0C0C10", borderRadius: 8, padding: "30px 34px" }}>
          <div className="between"><span className="mono" style={{ color: "#52525B" }}>Enquiry draft · not sent</span><span className="mono" style={{ color: "#1E7A2E" }}>facts only from the ledger</span></div>
          {draft ? <div style={{ fontSize: 15, lineHeight: 1.65, marginTop: 14, whiteSpace: "pre-wrap" }}>{draft}</div>
            : <p className="serif" style={{ fontSize: 22, color: "#52525B", marginTop: 14 }}>Press “Prepare enquiry” with the address from the institute page. Hermes writes under 150 words from the ledger, saves it to your outbox, and nothing is sent until you approve it. At most 3 a week.</p>}
        </article>
        <aside style={{ flex: "2 1 340px", minWidth: 0, background: "#E8E8E3", color: "#0C0C10", borderRadius: 8, padding: "22px 22px 14px" }}>
          <div className="anton" style={{ fontSize: 24 }}>Claim ledger</div>
          <table className="t" style={{ marginTop: 10, color: "#0C0C10" }}>
            <thead><tr><th style={{ width: "28%", color: "#52525B" }}>Theme</th><th style={{ color: "#52525B" }}>Backed by</th><th style={{ width: "24%", color: "#52525B" }}>Check</th></tr></thead>
            <tbody>
              {data.overlaps.length === 0 && <tr><td colSpan={3} style={{ color: "#52525B" }}>No shared themes found.</td></tr>}
              {data.overlaps.slice(0, 6).map((o: any, i: number) => (
                <tr key={i}><td className="mono" style={{ fontSize: 11, borderColor: "#C9C9C0" }}>{o.theme}</td>
                  <td style={{ borderColor: "#C9C9C0" }}>Their {o.their_paper.year} paper · your {txt(o.your_evidence) || "profile"}</td>
                  <td style={{ color: o.exact ? "#1E7A2E" : "#B4530A", borderColor: "#C9C9C0" }}>{o.exact ? "Quote found" : "Related only"}</td></tr>
              ))}
            </tbody>
          </table>
        </aside>
      </section>
    </>
  );
}

/* ================= Tracker ================= */

function Tracker() {
  const { data, error, loading, reload } = useApi<any>("/api/applications");
  const toast = useToast();
  const [prep, setPrep] = useState<any>(null);
  if (loading && !data) return <Loading what="Opening your tracker" />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  const cards: any[] = Object.values<any[]>(data.columns).flat();
  const now = Date.now() / 1000;
  const start = now - 9 * 86400, end = now + 18 * 86400, span = end - start;
  const pos = (t: number) => Math.max(0, Math.min(100, ((t - start) / span) * 100));
  const stageStyle: Record<string, [string, string, string]> = {
    saved: ["#C8F169", "#0C0C10", "Saved"], applied: ["#8C97FF", "#0C0C10", "Applied"], shortlisted: ["#5361FF", "#F4F4F6", "Shortlisted"],
    offer: ["#F3B4FF", "#0C0C10", "Offer"], rejected: ["#33333D", "#C9C9D1", "Closed"],
  };
  const ticks = [-7, 0, 7, 14].map((d) => now + d * 86400);
  const next = data.today?.find((a: any) => a.do === "prepare") ?? null;
  const shortlisted = data.columns.shortlisted?.[0];
  const prepFor = next?.opportunity_id ?? shortlisted?.opportunity_id;
  const set = async (id: string, stage: string, note: string) => {
    try { const r = await api(`/api/applications/${id}/stage`, { body: { stage, note } }); toast(r.ok ? `Moved to ${r.stage}.` : r.error); reload(); } catch (e: any) { toast(e.message); }
  };
  const openPrep = async () => {
    try { setPrep(await api(`/api/applications/${prepFor}/prep`)); } catch (e: any) { toast(e.message); }
  };
  return (
    <>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div><Kicker>Applications and research outreach</Kicker><h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Tracker</h1></div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
          <span className="mono" style={{ fontSize: 10, background: "#26262E", padding: "8px 12px", borderRadius: 999 }}>Discovered {data.discovered ?? "—"}</span>
          {Object.entries(stageStyle).map(([k, [bg, fg, l]]) => <span key={k} className="mono" style={{ fontSize: 10, background: bg, color: fg, padding: "8px 12px", borderRadius: 999 }}>{l} {data.counts[k] ?? 0}</span>)}
        </div>
      </div>
      <section className="card">
        <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Timeline</h2><span className="mono" style={{ color: "#8A8A94" }}>{new Date(start * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })} – {new Date(end * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" })}</span></div>
        {cards.length === 0 ? <div style={{ marginTop: 14 }}><Empty title="Nothing tracked yet">Save an opening from the radar, or tell Hermes “I applied to …”. Replies from companies move the cards automatically, and each move shows the sentence that caused it.</Empty></div> : (
          <div style={{ position: "relative", marginTop: 14 }}>
            <div style={{ display: "grid", gridTemplateColumns: "200px 1fr", alignItems: "end" }}>
              <span />
              <div style={{ position: "relative", height: 24 }}>{ticks.map((t, i) => <span key={i} className="mono" style={{ position: "absolute", left: `${pos(t)}%`, color: i === 1 ? "#C8F169" : "#8A8A94", transform: "translateX(-50%)", fontSize: 10 }}>{i === 1 ? "today" : new Date(t * 1000).toLocaleDateString(undefined, { day: "2-digit", month: "short" })}</span>)}</div>
            </div>
            {cards.map((c) => {
              const [bg, fg] = stageStyle[c.stage] ?? ["#26262E", "#F4F4F6"];
              const a = pos(Math.min(c.since_ts, now)), b = pos(c.deadline_ts && c.deadline_ts > now ? c.deadline_ts : now + 2 * 86400);
              const label = `${stageStyle[c.stage]?.[2] ?? c.stage}${c.moved_by?.from === "an email" ? " (from email)" : ""}${c.deadline ? ` · closes ${c.deadline.slice(5)}` : ""}`;
              return (
                <div key={c.opportunity_id} style={{ display: "grid", gridTemplateColumns: "200px 1fr", alignItems: "center", borderTop: "1px solid #22222A", minHeight: 52 }}>
                  <div><div style={{ fontWeight: 600, fontSize: 14 }}>{c.org ?? "—"}</div><div className="muted" style={{ fontSize: 12 }}>{c.title}</div></div>
                  <div style={{ position: "relative", height: 34 }}>
                    <div title={c.moved_by?.untrusted_evidence} style={{ position: "absolute", left: `${a}%`, width: `${Math.max(14, b - a)}%`, top: 2, height: 30, borderRadius: 999, background: c.stage === "saved" && c.days_left != null && c.days_left < 3 ? "transparent" : bg, border: c.stage === "saved" && c.days_left != null && c.days_left < 3 ? "2px dashed #FF8A3C" : 0, color: c.stage === "saved" && c.days_left != null && c.days_left < 3 ? "#FF8A3C" : fg, fontSize: 12, fontWeight: 600, display: "flex", alignItems: "center", padding: "0 12px", whiteSpace: "nowrap", overflow: "hidden" }}>{label}</div>
                  </div>
                </div>
              );
            })}
            <div style={{ position: "absolute", left: `calc(200px + (100% - 200px) * ${pos(now) / 100})`, top: 20, bottom: 0, width: 2, background: "#C8F169", pointerEvents: "none" }} />
          </div>
        )}
      </section>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
        <section className="card" style={{ flex: "1.4 1 460px", minWidth: 0 }}>
          <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Detected from your mail</h2><span className="mono" style={{ color: "#8A8A94" }}>last 30 days · correct anything wrong</span></div>
          <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 14 }}>
            {(data.detected ?? []).length === 0 && <p className="muted" style={{ fontSize: 14 }}>No status changes found in your mail recently.</p>}
            {(data.detected ?? []).map((e: any, i: number) => (
              <div key={i} style={{ background: "#0F0F14", border: `1px solid ${e.event === "rejected" ? "#FF8A3C" : "#26262E"}`, borderRadius: 14, padding: "14px 16px" }}>
                <div className="between" style={{ gap: 10 }}>
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 14 }}><b>{e.org ?? "—"}</b> · “{e.untrusted_evidence.slice(0, 90)}{e.untrusted_evidence.length > 90 ? "…" : ""}”</div>
                    <div className="muted" style={{ fontSize: 13, marginTop: 3 }}>Moved to <span style={{ color: "#C8F169" }}>{e.event}</span> · {e.date.slice(0, 10)}</div>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <Link className="btn sm" to={`/inbox?thread=${encodeURIComponent(e.thread_id)}`}>Open email</Link>
                    {e.event !== "applied" && <button className="btn sm" onClick={() => set(e.opportunity_id, "applied", "Corrected on the dashboard")}>Not this</button>}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>
        <section style={{ flex: "1 1 340px", minWidth: 0, background: "#F3B4FF", color: "#0C0C10", borderRadius: 22, padding: 24 }}>
          <div className="mono" style={{ color: "#3F3F46" }}>Interview prep · {next ? "started by the invite" : "for your next interview"}</div>
          <h2 className="serif" style={{ margin: "8px 0 12px", fontSize: 38, lineHeight: 1.05 }}>{next ? `${next.org ?? next.title}, ${next.when}` : shortlisted ? `${shortlisted.org ?? shortlisted.title}` : "No interview yet"}</h2>
          {prep?.ok ? (
            <div style={{ fontSize: 14, lineHeight: 1.6 }}>
              {[["They ask for", prep.they_ask_for.map((r: any) => r.skill).slice(0, 5).join(", ") || "not stated"], ["Your evidence", prep.your_evidence.map((e: any) => e.name).slice(0, 3).join(", ") || "none matched"],
                ["Weak spots", (prep.gaps ?? []).map((g: any) => txt(g.skill ?? g)).join(", ") || "none found"], ["Likely questions", `${prep.likely_questions.length} from the posting`]].map(([k, v]) => (
                <div key={k} className="between" style={{ borderTop: "1px solid #C890D6", padding: "10px 0" }}><span>{k}</span><span className="mono" style={{ fontSize: 10, textAlign: "right" }}>{v}</span></div>
              ))}
              <ol style={{ margin: "10px 0 0", paddingLeft: 18 }}>{prep.likely_questions.slice(0, 5).map((q: string) => <li key={q}>{q}</li>)}</ol>
            </div>
          ) : (
            <p style={{ fontSize: 14 }}>{prepFor ? "What they asked for, your matching evidence, weak spots, and likely questions from the posting." : "When a company shortlists you or sends an interview date, the prep pack starts here."}</p>
          )}
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 14 }}>
            <button className="btn dark" disabled={!prepFor} onClick={openPrep}>Open prep pack</button>
            {prep?.emails?.[0] && <span className="mono" style={{ fontSize: 10, alignSelf: "center" }}>{sender(prep.emails[0].from)} · {prep.emails[0].date.slice(0, 10)}</span>}
          </div>
        </section>
      </div>
    </>
  );
}

/* ================= Watching ================= */

function Watching() {
  const { data, error, loading, reload } = useApi<any>("/api/watchlist");
  const toast = useToast();
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [kind, setKind] = useState("company");
  const [busy, setBusy] = useState(false);
  if (loading && !data) return <Loading what="Opening your watchlist" />;
  if (error) return <ErrorBox error={error} retry={reload} />;
  if (!data) return null;
  const add = async () => {
    try { const r = await api("/api/watchlist", { body: { name, url, kind } }); toast(r.ok ? r.how : r.error); if (r.ok) { setName(""); setUrl(""); } reload(); } catch (e: any) { toast(e.message); }
  };
  const check = async () => {
    setBusy(true);
    try { const r = await api("/api/watchlist/check", { method: "POST" }); toast(`Checked ${r.checked} boards · ${r.new.length} new openings${r.errors.length ? ` · ${r.errors.length} failed` : ""}`); reload(); }
    catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  const remove = async (n: string) => { try { await api("/api/watchlist/remove", { body: { name: n } }); reload(); } catch (e: any) { toast(e.message); } };
  return (
    <>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div><Kicker>Companies and labs you chose · job boards checked every morning, no AI</Kicker><h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Watching</h1></div>
        <button className="btn go" disabled={busy || !data.watching.some((w: any) => w.ats)} onClick={check}>{busy ? "Checking…" : "Check boards now"}</button>
      </div>
      <section className="card" style={{ display: "flex", flexWrap: "wrap", gap: 10, alignItems: "flex-end" }}>
        <div style={{ flex: "1 1 200px" }}><label className="mono muted" htmlFor="wn">Name</label><input id="wn" className="input" style={{ marginTop: 6 }} value={name} onChange={(e) => setName(e.target.value)} placeholder="Optiver" /></div>
        <div style={{ flex: "2 1 300px" }}><label className="mono muted" htmlFor="wu">Careers link (optional)</label><input id="wu" className="input" style={{ marginTop: 6 }} value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://jobs.lever.co/…, boards.greenhouse.io/…, jobs.ashbyhq.com/…" /></div>
        <div className="seg" role="group" aria-label="Kind">{["company", "lab"].map((k) => <button key={k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>{k}</button>)}</div>
        <button className="btn go" disabled={!name.trim()} onClick={add}>Watch</button>
      </section>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill,minmax(260px,1fr))", gap: 14 }}>
        {data.watching.length === 0 && <Empty title="Not watching anything yet">Add 5–10 places you care about. Greenhouse, Lever and Ashby boards are checked by a script; others are searched when Hermes runs discovery.</Empty>}
        {data.watching.map((w: any) => (
          <div key={w.name} className="card" style={{ borderColor: w.last_error ? "#FF8A3C" : "#26262E" }}>
            <div className="between"><span className="mono" style={{ fontSize: 10, color: w.kind === "lab" ? "#F3B4FF" : "#8C97FF" }}>{w.kind}</span><span className="mono" style={{ fontSize: 10, color: w.ats ? "#C8F169" : "#8A8A94" }}>{w.ats ? `${w.ats} · script` : "web search"}</span></div>
            <div className="serif" style={{ fontSize: 28, marginTop: 8 }}>{w.name}</div>
            <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>{w.openings_found} relevant openings found{w.last_checked ? ` · checked ${new Date(w.last_checked * 1000).toLocaleDateString()}` : ""}</div>
            {w.last_error && <div style={{ color: "#FF8A3C", fontSize: 12, marginTop: 6 }}>{w.last_error}</div>}
            <button className="btn sm" style={{ marginTop: 12 }} onClick={() => remove(w.name)}>Stop watching</button>
          </div>
        ))}
      </div>
      <section className="card">
        <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 22 }}>Discovery</h2><span className="mono" style={{ color: "#8A8A94" }}>what Hermes searched on the web</span></div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 12 }}>{(data.plan ?? []).map((q: string) => <span key={q} className="mono" style={{ fontSize: 10, border: "1px solid #33333D", borderRadius: 999, padding: "6px 10px" }}>next: {q}</span>)}</div>
        <div className="list" style={{ marginTop: 12 }}>
          {(data.discovery ?? []).length === 0 && <p className="muted" style={{ fontSize: 14 }}>No web searches yet. Ask Hermes: “look for internships that fit me”.</p>}
          {(data.discovery ?? []).map((r: any, i: number) => <div key={i} className="between" style={{ padding: "9px 0", fontSize: 14 }}><span>{r.query}</span><span className="mono dim" style={{ fontSize: 10 }}>{r.when.slice(0, 16)} · read {r.results} · registered {r.registered}</span></div>)}
        </div>
      </section>
    </>
  );
}
