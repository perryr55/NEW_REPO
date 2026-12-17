import { useState } from "react";
import { api, useApi } from "../api";
import { ErrorBox, Loading, useToast } from "./ui";

/* The CV cabinet: several CVs (any field), each a drawer with its own versions,
   and one profile of verified knowledge underneath. */

const FIELD_COLOR: Record<string, string> = {
  research: "#8C97FF", software: "#C8F169", data: "#5361FF", ai_ml: "#C8F169", product: "#FFD84D", design: "#F3B4FF",
  finance: "#FF8A3C", consulting: "#FFD84D", marketing: "#F3B4FF", sales: "#FF8A3C", operations: "#8C97FF", hr: "#F3B4FF",
  law: "#FFE98A", health: "#C8F169", education: "#FFD84D", core_engineering: "#8C97FF", creative: "#F3B4FF",
  public_social: "#C8F169", general: "#E8E8E3", other: "#E8E8E3",
};
const fc = (k?: string) => FIELD_COLOR[k ?? "general"] ?? "#E8E8E3";
const when = (ts?: number) => (ts ? new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "2-digit" }) : "");

export default function CvVault() {
  const { data, error, loading, reload } = useApi<any>("/api/cvs");
  if (loading && !data) return <section className="card"><Loading what="Opening your CV cabinet" /></section>;
  if (error) return <section className="card"><ErrorBox error={error} retry={reload} /></section>;
  if (!data) return null;
  return (
    <section style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="between" style={{ alignItems: "flex-end", flexWrap: "wrap", gap: 12 }}>
        <div>
          <div className="mono muted">Each CV tells part of your story · one verified profile underneath</div>
          <h2 className="anton" style={{ margin: "6px 0 0", fontSize: 40 }}>The CV cabinet</h2>
        </div>
        <Knowledge k={data.knowledge} emphasis={data.emphasis} />
      </div>
      {data.review?.length > 0 && <Questions items={data.review} categories={data.categories} reload={reload} />}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))", gap: 14, alignItems: "start" }}>
        {data.cvs.map((v: any) => <Drawer key={v.variant_id} v={v} reload={reload} />)}
        {data.not_filed.filter((u: any) => u.has_facts).map((u: any) => <Unfiled key={u.document_id} u={u} categories={data.categories} reload={reload} />)}
        <AddCv cvs={data.cvs} categories={data.categories} reload={reload} />
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "stretch" }}>
        <Fields fields={data.fields ?? []} />
        <KnowledgeMap map={data.map} />
      </div>
      <EvidenceSearch />
    </section>
  );
}

function Knowledge({ k, emphasis }: { k: any; emphasis: any[] | null }) {
  const cells: [number, string][] = [[k?.projects_and_roles ?? 0, "projects & roles"], [k?.claims ?? 0, "evidence bullets"], [k?.skills ?? 0, "linked skills"]];
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
      {cells.map(([n, l]) => (
        <div key={l} style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 16, padding: "10px 16px", minWidth: 110 }}>
          <div className="anton" style={{ fontSize: 30, color: "#C8F169" }}>{n}</div>
          <div className="mono muted" style={{ fontSize: 10 }}>{l}</div>
        </div>
      ))}
      {emphasis?.length ? <div style={{ alignSelf: "center", fontSize: 13, maxWidth: 220 }} className="muted">You read most as <b style={{ color: "#F4F4F6" }}>{emphasis[0].label}</b>{emphasis[1] ? <> and <b style={{ color: "#F4F4F6" }}>{emphasis[1].label}</b></> : null}</div> : null}
    </div>
  );
}

function Drawer({ v, reload }: { v: any; reload: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState<number | null>(null);
  const color = fc(v.category);
  const active = v.versions.find((x: any) => x.state === "active");
  const toggleUse = async (k: string) => {
    const cur: string[] = v.use_for.includes("all") ? [] : v.use_for;
    const next = k === "all" ? ["all"] : cur.includes(k) ? cur.filter((x) => x !== k) : [...cur, k];
    try { await api(`/api/cvs/variant/${v.variant_id}`, { body: { use_for: next.length ? next : ["all"] } }); reload(); } catch (e: any) { toast(e.message); }
  };
  const use = async (doc: number) => {
    try { const r = await api("/api/cvs/active", { body: { document_id: doc } }); toast(`Now using ${r.active}`); reload(); } catch (e: any) { toast(e.message); }
  };
  return (
    <article style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 20, overflow: "hidden", display: "flex", flexDirection: "column" }}>
      <div style={{ background: color, color: "#0C0C10", padding: "8px 16px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span className="mono" style={{ fontSize: 10, letterSpacing: ".14em", textTransform: "uppercase" }}>{v.category_label}</span>
        <span className="mono" style={{ fontSize: 10 }}>{v.versions.length} version{v.versions.length === 1 ? "" : "s"}</span>
      </div>
      <div style={{ padding: "16px 18px", display: "flex", flexDirection: "column", gap: 12, flex: 1 }}>
        <div className="serif" style={{ fontSize: 30, lineHeight: 1.05 }}>{v.name}</div>
        <div aria-label="Versions" style={{ display: "flex", alignItems: "center", gap: 0 }}>
          {[...v.versions].reverse().map((x: any, i: number, arr: any[]) => (
            <div key={x.document_id} style={{ display: "flex", alignItems: "center" }}>
              <button type="button" title={`v${x.version} · ${when(x.filed_at ?? x.loaded_at)}${x.state === "active" ? " · in use" : ""}`}
                onClick={() => setOpen(open === x.document_id ? null : x.document_id)}
                style={{ width: 34, height: 34, borderRadius: 34, border: `2px solid ${x.state === "active" ? color : "#3A3A44"}`,
                  background: x.state === "active" ? color : open === x.document_id ? "#26262E" : "transparent",
                  color: x.state === "active" ? "#0C0C10" : "#C9C9D1", font: "600 12px Inter,sans-serif", cursor: "pointer" }}>v{x.version}</button>
              {i < arr.length - 1 && <span style={{ width: 22, height: 2, background: "#3A3A44" }} />}
            </div>
          ))}
          {active && <span className="mono muted" style={{ fontSize: 10, marginLeft: 12 }}>{active.entities} projects/roles · {active.claims} bullets</span>}
        </div>
        {v.emphasis?.length ? (
          <div>
            <div style={{ display: "flex", height: 8, borderRadius: 8, overflow: "hidden", background: "#0C0C10" }}>
              {v.emphasis.map((e: any) => <span key={e.category} title={`${e.label} ${(e.share * 100).toFixed(0)}%`} style={{ width: `${e.share * 100}%`, background: fc(e.category), opacity: 0.85 }} />)}
            </div>
            <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Reads as {v.emphasis.slice(0, 2).map((e: any) => `${e.label} ${(e.share * 100).toFixed(0)}%`).join(" · ")}</div>
          </div>
        ) : null}
        {open && <Changes doc={open} active={v.versions.find((x: any) => x.document_id === open)?.state === "active"} onUse={() => use(open)} />}
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: "auto" }}>
          <span className="mono muted" style={{ fontSize: 10, alignSelf: "center", marginRight: 4 }}>Use for</span>
          {["all", "jobs", "research", "outreach"].map((k) => {
            const on = v.use_for.includes(k);
            return <button key={k} type="button" onClick={() => toggleUse(k)} className="chip" style={{ cursor: "pointer", border: 0, background: on ? color : "#26262E", color: on ? "#0C0C10" : "#C9C9D1" }}>{k}</button>;
          })}
        </div>
      </div>
    </article>
  );
}

function Changes({ doc, active, onUse }: { doc: number; active: boolean; onUse: () => void }) {
  const { data, loading } = useApi<any>(`/api/cvs/compare?a=${doc}`);
  if (loading || !data) return <div className="muted" style={{ fontSize: 13 }}>Reading the changes…</div>;
  const rows: any[] = (data.changes ?? []).filter((c: any) => c.kind !== "unchanged");
  const mark: Record<string, [string, string]> = { added: ["+", "#C8F169"], modified: ["~", "#FFD84D"], removed: ["−", "#FF8A3C"] };
  return (
    <div style={{ background: "#0F0F14", borderRadius: 14, padding: 12, fontSize: 13 }}>
      {data.note ? <div className="muted">{data.note}</div> : <div className="mono muted" style={{ fontSize: 10, marginBottom: 6 }}>Changed since {data.revises}</div>}
      {rows.slice(0, 8).map((c, i) => (
        <div key={i} style={{ display: "flex", gap: 8, padding: "4px 0" }}>
          <b style={{ color: mark[c.kind]?.[1], width: 12 }}>{mark[c.kind]?.[0]}</b>
          <span>{c.entity ? <>Project or role <b>{c.entity}</b> left out{c.decision === "pending" ? " (asked below)" : c.decision === "keep" ? ", still true" : ", withdrawn"}</>
            : c.kind === "modified" ? <>{c.after}{c.numbers_added?.length ? <span style={{ color: "#FFD84D" }}> ({c.numbers_removed?.join(", ")} → {c.numbers_added.join(", ")})</span> : null}</> : c.text}</span>
        </div>
      ))}
      {!active && <button type="button" className="btn sm" style={{ marginTop: 8 }} onClick={onUse}>Use this version</button>}
    </div>
  );
}

function Questions({ items, categories, reload }: { items: any[]; categories: any[]; reload: () => void }) {
  const toast = useToast();
  const answer = async (it: any, a: string) => {
    try { await api(`/api/cvs/decide/${it.kind}/${it.id}`, { body: { answer: a } }); reload(); } catch (e: any) { toast(e.message); }
  };
  const OPTS: Record<string, [string, string][]> = {
    same_project: [["same", "Same one"], ["different", "Different"]],
    left_out: [["keep", "Still true"], ["withdraw", "No longer true"]],
    metric: [["a", "First is right"], ["b", "Second is right"], ["separate", "Both: different experiments"]],
    proficiency: [["accept", "Keep stronger wording"], ["dismiss", "Ask me later"]],
  };
  const visible = items.filter((i) => i.kind !== "unfiled");
  if (!visible.length) return null;
  return (
    <div style={{ background: "#FFE98A", color: "#0C0C10", borderRadius: 20, padding: "16px 20px" }}>
      <div className="between"><b className="anton" style={{ fontSize: 22 }}>Only you can answer these</b><span className="mono" style={{ fontSize: 10 }}>{visible.length} open</span></div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 10 }}>
        {visible.slice(0, 6).map((it) => (
          <div key={`${it.kind}${it.id}`} style={{ borderTop: "1px dashed #0C0C1033", paddingTop: 10 }}>
            <div className="serif" style={{ fontSize: 18 }}>{it.question}</div>
            {it.kind === "same_project" && it.detail?.shared?.length ? <div style={{ fontSize: 12, marginTop: 4 }}>Both mention: {it.detail.shared.slice(0, 4).join(", ")}</div> : null}
            <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap" }}>
              {(OPTS[it.kind] ?? []).map(([a, l]) => <button key={a} type="button" className="btn sm" style={{ borderColor: "#0C0C10", color: "#0C0C10" }} onClick={() => answer(it, a)}>{l}</button>)}
            </div>
          </div>
        ))}
      </div>
      {categories && null}
    </div>
  );
}

function CategoryPick({ categories, value, onChange }: { categories: any[]; value: string; onChange: (k: string) => void }) {
  return (
    <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }} role="radiogroup" aria-label="What is this CV for">
      {categories.map((c) => (
        <button key={c.category} type="button" role="radio" aria-checked={value === c.category} onClick={() => onChange(c.category)}
          className="chip" style={{ cursor: "pointer", border: 0, background: value === c.category ? fc(c.category) : "#26262E", color: value === c.category ? "#0C0C10" : "#C9C9D1" }}>{c.label}</button>
      ))}
    </div>
  );
}

function Unfiled({ u, categories, reload }: { u: any; categories: any[]; reload: () => void }) {
  const toast = useToast();
  const [cat, setCat] = useState("");
  const [name, setName] = useState("");
  const [custom, setCustom] = useState("");
  const file = async () => {
    try { await api("/api/cvs/file", { body: { document_id: u.document_id, category: cat, name: name || undefined, custom_label: custom || undefined } }); toast("Filed. Checking it against your other CVs."); reload(); }
    catch (e: any) { toast(e.message); }
  };
  return (
    <article style={{ border: "2px dashed #FF8A3C", borderRadius: 20, padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="mono" style={{ color: "#FF8A3C", fontSize: 10 }}>Not filed yet</div>
      <div className="serif" style={{ fontSize: 24 }}>{u.filename ?? "Pasted CV"}</div>
      <div className="muted" style={{ fontSize: 13 }}>What is this CV for? You choose; I only suggest.</div>
      <CategoryPick categories={categories} value={cat} onChange={setCat} />
      {cat === "other" && <input className="input" placeholder="In your words, e.g. Public policy fellowships" value={custom} onChange={(e) => setCustom(e.target.value)} />}
      <input className="input" placeholder="Name, e.g. Finance CV" value={name} onChange={(e) => setName(e.target.value)} />
      <button type="button" className="btn go" disabled={!cat} onClick={file}>File this CV</button>
    </article>
  );
}

function AddCv({ cvs, categories, reload }: { cvs: any[]; categories: any[]; reload: () => void }) {
  const toast = useToast();
  const [open, setOpen] = useState(cvs.length === 0);
  const [path, setPath] = useState("~/Documents/CV.pdf");
  const [mode, setMode] = useState<"new" | "update">("new");
  const [variant, setVariant] = useState<number>(cvs[0]?.variant_id ?? 0);
  const [cat, setCat] = useState("");
  const [custom, setCustom] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    const filing = mode === "update" ? `update_of=${variant}` : `category="${cat}", cv_name="${name || "My CV"}"${cat === "other" ? `, custom_category="${custom}"` : ""}`;
    const q = `Load my CV at ${path} with load_cv(path, ${filing}) - I have chosen this, do not ask again. Then extract it and call submit_cv_extraction; only facts from the file. Tell me what needs my review.`;
    try { const r = await api("/api/ask", { body: { question: q } }); toast(r.ok ? "Hermes read and filed your CV." : r.error); reload(); setOpen(false); }
    catch (e: any) { toast(e.message); } finally { setBusy(false); }
  };
  if (!open) return (
    <button type="button" onClick={() => setOpen(true)} style={{ border: "2px dashed #33333D", borderRadius: 20, minHeight: 200, background: "transparent", color: "#C9C9D1", cursor: "pointer", font: "16px Inter,sans-serif" }}>
      <span className="anton" style={{ fontSize: 40, display: "block", color: "#C8F169" }}>+</span>Add a CV or a new version
    </button>
  );
  const ready = path.trim() && (mode === "update" ? variant : cat && (cat !== "other" || custom.trim()));
  return (
    <article style={{ border: "2px dashed #33333D", borderRadius: 20, padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
      <label className="mono muted" htmlFor="cvpath" style={{ fontSize: 10 }}>Path (Downloads, Documents or Desktop)</label>
      <input id="cvpath" className="input" value={path} onChange={(e) => setPath(e.target.value)} />
      {cvs.length > 0 && (
        <div style={{ display: "flex", gap: 6 }}>
          {(["new", "update"] as const).map((m) => <button key={m} type="button" className="btn sm" onClick={() => setMode(m)} style={mode === m ? { background: "#C8F169", color: "#0C0C10", borderColor: "#C8F169" } : {}}>{m === "new" ? "A new CV" : "New version of…"}</button>)}
        </div>
      )}
      {mode === "update" && cvs.length > 0 ? (
        <select className="input" value={variant} onChange={(e) => setVariant(Number(e.target.value))} aria-label="Which CV">
          {cvs.map((v) => <option key={v.variant_id} value={v.variant_id}>{v.name} (now v{v.versions[0]?.version})</option>)}
        </select>
      ) : (
        <>
          <div className="muted" style={{ fontSize: 13 }}>What is it for?</div>
          <CategoryPick categories={categories} value={cat} onChange={setCat} />
          {cat === "other" && <input className="input" placeholder="In your words" value={custom} onChange={(e) => setCustom(e.target.value)} />}
          <input className="input" placeholder="Name, e.g. Research CV" value={name} onChange={(e) => setName(e.target.value)} />
        </>
      )}
      <button type="button" className="btn go" disabled={!ready || busy} onClick={go}>{busy ? "Reading… (a minute or two)" : "Read and file it"}</button>
    </article>
  );
}

function Fields({ fields }: { fields: any[] }) {
  if (!fields.length) return null;
  const max = Math.max(...fields.map((f) => f.strength), 0.01);
  return (
    <section className="card" style={{ flex: "1 1 300px", minWidth: 0 }}>
      <h3 className="anton" style={{ margin: 0, fontSize: 22 }}>You, field by field</h3>
      <div className="mono muted" style={{ fontSize: 10, marginTop: 4 }}>Strength of evidence across all CVs · not a skill rating</div>
      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 14 }}>
        {fields.slice(0, 7).map((f) => (
          <div key={f.category}>
            <div className="between" style={{ fontSize: 13 }}><span>{f.label}</span><span className="mono muted">{f.strength.toFixed(2)}</span></div>
            <div style={{ height: 6, background: "#0C0C10", borderRadius: 6, marginTop: 4 }}><div style={{ width: `${(f.strength / max) * 100}%`, height: "100%", borderRadius: 6, background: fc(f.category) }} /></div>
          </div>
        ))}
      </div>
    </section>
  );
}

function KnowledgeMap({ map }: { map: any }) {
  if (!map?.entities?.length) return null;
  const W = 640, colX = [70, 300, 540];
  const rowsH = Math.max(map.cvs.length, map.entities.length, map.skills.length);
  const H = 60 + rowsH * 30;
  const y = (i: number, n: number) => 50 + (i + 0.5) * ((H - 60) / Math.max(n, 1));
  const pos: Record<string, [number, number]> = {};
  map.cvs.forEach((c: any, i: number) => { pos[c.id] = [colX[0], y(i, map.cvs.length)]; });
  map.entities.forEach((e: any, i: number) => { pos[e.id] = [colX[1], y(i, map.entities.length)]; });
  map.skills.forEach((s: any, i: number) => { pos[s.id] = [colX[2], y(i, map.skills.length)]; });
  const short = (t: string, n = 26) => (t.length > n ? t.slice(0, n - 1) + "…" : t);
  return (
    <section className="card" style={{ flex: "2 1 520px", minWidth: 0 }}>
      <div className="between"><h3 className="anton" style={{ margin: 0, fontSize: 22 }}>How your CVs connect</h3>
        <span className="mono muted" style={{ fontSize: 10 }}>{map.shared_entities} shared across CVs</span></div>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", marginTop: 8 }} role="img" aria-label="CVs, their projects and roles, and the skills they show">
        <text x={colX[0]} y={24} fill="#8A8A94" fontSize="10" textAnchor="middle" fontFamily="JetBrains Mono">CVs</text>
        <text x={colX[1]} y={24} fill="#8A8A94" fontSize="10" textAnchor="middle" fontFamily="JetBrains Mono">PROJECTS & ROLES</text>
        <text x={colX[2]} y={24} fill="#8A8A94" fontSize="10" textAnchor="middle" fontFamily="JetBrains Mono">SKILLS</text>
        {map.links.filter((l: any) => pos[l.from] && pos[l.to]).map((l: any, i: number) => {
          const [x1, y1] = pos[l.from], [x2, y2] = pos[l.to];
          const shared = map.entities.find((e: any) => e.id === l.to)?.in_cvs > 1;
          return <path key={i} d={`M${x1 + 50} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2 - 60} ${y2}`} fill="none"
            stroke={shared ? "#C8F169" : "#3A3A44"} strokeWidth={shared ? 1.6 : 1} opacity={0.8} />;
        })}
        {map.cvs.map((c: any) => <g key={c.id}><rect x={pos[c.id][0] - 56} y={pos[c.id][1] - 12} width={112} height={24} rx={12} fill="#26262E" /><text x={pos[c.id][0]} y={pos[c.id][1] + 4} fill="#F4F4F6" fontSize="11" textAnchor="middle" fontFamily="Inter">{short(c.label, 16)}</text></g>)}
        {map.entities.map((e: any) => <g key={e.id}><circle cx={pos[e.id][0] - 66} cy={pos[e.id][1]} r={4} fill={e.in_cvs > 1 ? "#C8F169" : e.kind === "Role" ? "#F3B4FF" : "#8C97FF"} /><text x={pos[e.id][0] - 56} y={pos[e.id][1] + 4} fill="#E8E8E3" fontSize="11" fontFamily="Inter">{short(e.label)}</text></g>)}
        {map.skills.map((s: any) => <text key={s.id} x={pos[s.id][0] - 54} y={pos[s.id][1] + 4} fill="#A1A1AA" fontSize="11" fontFamily="Inter">{short(s.label, 22)}</text>)}
      </svg>
      <div className="muted" style={{ fontSize: 12 }}>Lime lines: one project described in more than one CV, counted once.</div>
    </section>
  );
}

function EvidenceSearch() {
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const go = async (e?: React.FormEvent) => {
    e?.preventDefault();
    if (!q.trim()) return;
    setBusy(true);
    try { setRes(await api(`/api/cvs/evidence?q=${encodeURIComponent(q)}`)); } finally { setBusy(false); }
  };
  const ROUTE: Record<string, string> = { keyword: "#FFD84D", claim: "#8C97FF", entity: "#F3B4FF", graph: "#C8F169" };
  return (
    <section className="card">
      <form onSubmit={go} style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
        <h3 className="anton" style={{ margin: 0, fontSize: 22, flex: "0 0 auto" }}>What have I done that shows…</h3>
        <input className="input" style={{ flex: "1 1 260px" }} value={q} onChange={(e) => setQ(e.target.value)} placeholder="stakeholder management, calibration, campaign results…" />
        <button className="btn go" disabled={busy}>{busy ? "Looking…" : "Search all CVs"}</button>
      </form>
      {res && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 14 }}>
          {!res.results?.length && <div className="muted">{res.hint ?? "Nothing found in your CVs."}</div>}
          {res.results?.map((r: any) => (
            <div key={r.claim_id} style={{ background: "#0F0F14", borderRadius: 14, padding: "12px 14px" }}>
              <div style={{ fontSize: 15 }}>“{r.quote}”</div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 8, alignItems: "center" }}>
                {r.project_or_role && <b style={{ fontSize: 13 }}>{r.project_or_role}</b>}
                {r.in_cvs.map((c: string) => <span key={c} className="chip" style={{ background: "#26262E", color: "#C9C9D1" }}>{c}</span>)}
                {r.found_by.map((f: string) => <span key={f} className="chip" style={{ background: ROUTE[f] }}>{f}</span>)}
                {r.inferred && <span className="chip" style={{ background: "#FF8A3C" }}>related, not the same</span>}
              </div>
              {r.graph_path && <div className="mono muted" style={{ fontSize: 10, marginTop: 6 }}>{r.graph_path.filter(Boolean).join(" → ")}</div>}
            </div>
          ))}
          {res.confidence && res.results?.length > 0 && <div className="mono muted" style={{ fontSize: 10 }}>Confidence {res.confidence} · routes: {res.routes.join(", ")}</div>}
        </div>
      )}
    </section>
  );
}

/* For an opportunity dossier: which CV to send, and what it misses. */
export function CvPick({ oppId }: { oppId: string }) {
  const [on, setOn] = useState(false);
  const { data, loading, error } = useApi<any>(on ? `/api/cvs/recommend/${encodeURIComponent(oppId)}` : null);
  if (!on) return <button type="button" className="btn" onClick={() => setOn(true)}>Which CV should I send?</button>;
  if (loading) return <Loading what="Scoring each of your CVs" />;
  if (error) return <ErrorBox error={error} />;
  if (!data?.ok) return <div className="muted">{data?.error}</div>;
  if (!data.cvs?.length) return <div className="muted">{data.note}</div>;
  return (
    <div style={{ background: "#0F0F14", border: "1px solid #26262E", borderRadius: 18, padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
      <div className="between"><b>Send: {data.recommended.split(" (")[0]}</b><span className="mono muted" style={{ fontSize: 10 }}>you overall {data.candidate_fit}</span></div>
      <div className="muted" style={{ fontSize: 13 }}>{data.why}</div>
      {data.cvs.map((c: any) => (
        <div key={c.document_id} style={{ display: "grid", gridTemplateColumns: "150px 1fr 40px", gap: 10, alignItems: "center", fontSize: 13, opacity: c.allowed_for_task ? 1 : 0.5 }}>
          <span title={c.allowed_for_task ? "" : "You keep this CV for other tasks"}>{c.cv.split(" (")[0]}</span>
          <div style={{ height: 8, background: "#26262E", borderRadius: 8, position: "relative" }}>
            <div style={{ width: `${c.fit}%`, height: "100%", borderRadius: 8, background: c.document_id === data.recommended_document_id ? "#C8F169" : "#8C97FF" }} />
            <div title="Your fit using all CVs" style={{ position: "absolute", left: `${data.candidate_fit}%`, top: -3, width: 2, height: 14, background: "#F4F4F6" }} />
          </div>
          <b>{c.fit}</b>
        </div>
      ))}
      {data.representation_gaps?.length > 0 && (
        <div style={{ fontSize: 13 }}><span className="mono" style={{ color: "#FFD84D", fontSize: 10 }}>You have it, this CV doesn’t show it</span>
          {data.representation_gaps.map((g: any) => <div key={g.requirement} style={{ marginTop: 4 }}>{g.requirement}{g.shown_in?.length ? <span className="muted"> · in {g.shown_in.map((s: string) => s.split(" (")[0]).join(", ")}</span> : null}</div>)}
        </div>
      )}
      {data.suggested_additions?.length > 0 && (
        <div style={{ fontSize: 13 }}><span className="mono" style={{ color: "#C8F169", fontSize: 10 }}>Add from your other CVs (exact words)</span>
          {data.suggested_additions.map((a: any, i: number) => <div key={i} style={{ marginTop: 6, borderLeft: "3px solid #C8F169", paddingLeft: 10 }}>“{a.quote}”<div className="muted" style={{ fontSize: 12 }}>{a.from_cv.split(" (")[0]} · adds {a.adds.join(", ")}</div></div>)}
        </div>
      )}
      {data.genuine_gaps?.length > 0 && <div style={{ fontSize: 13 }}><span className="mono" style={{ color: "#FF8A3C", fontSize: 10 }}>No CV shows</span> {data.genuine_gaps.map((g: any) => g.requirement).join(", ")}</div>}
    </div>
  );
}
