import { CSSProperties, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, useApi } from "../api";

// The opening page, ported from the approved design canvas ("01 Opening page").
// Floating cards and archive drawers are sample records (the footer says so);
// the console is live: it asks Hermes, and the chips go to the real desks.

const CSS = `
.w-root{background:#0C0C10;color:#F4F4F6;font-family:Inter,system-ui,sans-serif;min-height:100vh;overflow:hidden}
.w-root a{color:#C8F169}.w-root a:hover{color:#E2FFA0}
.w-mono{font-family:'JetBrains Mono',monospace;font-size:12px;letter-spacing:.14em;text-transform:uppercase}
.w-anton{font-family:Anton,Impact,sans-serif;text-transform:uppercase;line-height:.92;letter-spacing:.005em;font-weight:400}
.w-serif{font-family:'Instrument Serif',Georgia,serif;font-style:italic;font-weight:400}
@keyframes w-floaty{from{transform:translateY(0)}to{transform:translateY(-12px)}}
@keyframes w-blink{50%{opacity:0}}
@keyframes w-drift{from{transform:translate(0,0) rotate(-24deg)}to{transform:translate(-40px,26px) rotate(-24deg)}}
.w-float{animation:w-floaty 3.4s ease-in-out infinite alternate}
.w-blink{animation:w-blink 1.1s steps(1) infinite}
.w-comet{animation:w-drift 6s ease-in-out infinite alternate}
.w-chip{font-size:11px;background:transparent;color:#F4F4F6;border:1px solid #33333D;border-radius:999px;padding:10px 14px;min-height:44px;cursor:pointer}
.w-chip:hover{border-color:#C8F169;color:#C8F169}
@media (prefers-reduced-motion: reduce){.w-float,.w-blink,.w-comet{animation:none}}
@media (max-width:980px){.w-orbit{display:none}.w-hands{display:none}}
`;

const DRAWERS = [
  { label: "Placement mail", color: "#FF8A3C", kind: "A · Advertised opening", file: "№ 041", title: "Quant Research Intern", org: "Aurora Capital · via CDC announcement", stamp: "Verified · quote on source", stampColor: "#1E7A2E",
    fields: [["Deadline", "20 Dec 2026, 17:00 IST"], ["Eligibility", "B.Tech 2nd–3rd year · eligible"], ["Fit", "84 · strong"], ["Known contact", "1 senior · corresponded"]],
    src: "Placement cell email · Gmail", when: "16 Dec 2026 · 21:14", quote: "Applications close on 20 December 2026, 5 PM.", hash: "sha256 9f2c…41ad · idempotent" },
  { label: "Career pages", color: "#5361FF", kind: "A · Advertised opening", file: "№ 052", title: "ML Engineering Intern", org: "Halcyon Systems · official careers board", stamp: "Verified · page changed today", stampColor: "#1E7A2E",
    fields: [["Location", "Bengaluru · 10–12 weeks"], ["Intake", "Summer 2027"], ["Fit", "78 · good"], ["Gap that matters", "Docker · +5 fit if shown"]],
    src: "Public job-board feed · watched page", when: "17 Dec 2026 · 06:00", quote: "Summer 2027 internship, Bengaluru, 10 to 12 weeks.", hash: "sha256 c1e0…8b72 · diffed vs 15 Dec" },
  { label: "Papers", color: "#8C97FF", kind: "C · Speculative research lead", file: "№ 077", title: "Compositional generalisation", org: "Prof. A. Rao · Vireo Language Lab", stamp: "Recruitment unconfirmed", stampColor: "#B4530A",
    fields: [["Recent papers", "3 match your interests"], ["Alignment", "81 · interest and method"], ["Contact", "Listed on official lab page"], ["Suggested action", "Careful enquiry, 1 paper cited"]],
    src: "OpenAlex works · lab homepage", when: "17 Dec 2026 · 06:04", quote: "We study how architectural biases shape systematic generalisation.", hash: "openalex A50… · page sha256 77d1…" },
  { label: "Lab pages", color: "#F3B4FF", kind: "B · Explicit research opening", file: "№ 080", title: "Visiting undergraduates", org: "Kite Signal Processing Group", stamp: "Verified · quote on source", stampColor: "#1E7A2E",
    fields: [["Window", "Summer 2027"], ["How to apply", "Form on lab site"], ["Alignment", "88 · signal processing"], ["Funding", "Unknown · not stated"]],
    src: "Official lab page", when: "16 Dec 2026 · 22:40", quote: "We welcome applications from undergraduate students for summer 2027.", hash: "sha256 3aa9…0e15" },
  { label: "Alumni", color: "#C8F169", kind: "Contact · evidence-backed", file: "№ 112", title: "A senior on the desk", org: "Quant researcher · Aurora Capital", stamp: "Affiliation verified", stampColor: "#1E7A2E",
    fields: [["Relationship", "You corresponded 3 times"], ["Last contact", "Oct 2026"], ["Shared", "Same department"], ["Intent", "Guidance, not a referral ask"]],
    src: "Your Gmail thread · alumni CSV row", when: "17 Dec 2026 · 06:10", quote: "Happy to chat about the desk, ping me in December.", hash: "thread 18c2… · csv row 14" },
  { label: "Your evidence", color: "#FFD84D", kind: "Candidate evidence · E7", file: "№ 007", title: "GPT from scratch", org: "Your CV · projects section", stamp: "Used in 2 drafts", stampColor: "#1E3A8A",
    fields: [["Shows", "Attention, rotary embeddings"], ["Linked skills", "PyTorch · transformers"], ["Cited by", "Letter №041 · enquiry №077"], ["Status", "Accepted by you"]],
    src: "cv_2026.pdf · page 1", when: "Loaded 14 Dec 2026", quote: "Implemented attention and rotary positional embeddings from scratch.", hash: "cv sha256 5be2…" },
];

const ORBITS: { tag: string; tagBg: string; meta?: string; title: string; sub: string; pos: CSSProperties; delay: string; width: number }[] = [
  { tag: "Closes in 3d", tagBg: "#FF8A3C", meta: "CDC mail", title: "Quant Research Intern", sub: "Fit 84 · eligible · 1 alumnus", pos: { left: -210, top: 40 }, delay: "0s", width: 250 },
  { tag: "Research lead", tagBg: "#8C97FF", title: "3 new papers match you", sub: "Recruitment unconfirmed", pos: { left: -230, top: 168 }, delay: ".8s", width: 230 },
  { tag: "WhatsApp", tagBg: "#C8F169", title: "“prepare my application for 1”", sub: "Draft ready · not sent", pos: { right: -200, top: 20 }, delay: ".4s", width: 230 },
  { tag: "Interview", tagBg: "#F3B4FF", title: "Fri 10:30 proposed", sub: "Prep pack from what you sent", pos: { right: -230, top: 150 }, delay: "1.2s", width: 220 },
];

const STARS: [string, string, number, string, number][] = [
  ["8%", "12%", 3, "#F4F4F6", 0.7], ["22%", "44%", 2, "#F4F4F6", 0.5], ["71%", "9%", 3, "#F4F4F6", 0.6], ["88%", "36%", 2, "#F4F4F6", 0.5],
  ["55%", "4%", 2, "#C8F169", 0.8], ["14%", "70%", 3, "#8C97FF", 0.8], ["93%", "66%", 3, "#F3B4FF", 0.8],
];

export default function Welcome(_: { onSearch?: () => void }) {
  const { data } = useApi<any>("/api/today");
  const first = data?.setup?.first_run ?? true;
  const nav = useNavigate();
  const [sel, setSel] = useState(0);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<string | null>(null);
  const d = DRAWERS[sel];

  const ask = async (question = q) => {
    if (!question.trim()) return;
    setBusy(true); setAnswer(null);
    try { const r = await api("/api/ask", { body: { question } }); setAnswer(r.ok ? r.answer : r.error); }
    catch (e: any) { setAnswer(e.message); }
    finally { setBusy(false); }
  };
  const chips: [string, () => void][] = [
    ["Brief me", () => nav("/")],
    ["What should I apply to today?", () => nav("/opportunities")],
    ["Do I know anyone there?", () => nav("/people")],
    ["Find labs like my interests", () => nav("/opportunities?tab=research")],
  ];
  const jump = (id: string) => (e: React.MouseEvent) => { e.preventDefault(); document.getElementById(id)?.scrollIntoView({ behavior: "smooth" }); };
  const navLink: CSSProperties = { color: "#C9C9D1", textDecoration: "none" };
  const pill = (border: string, color?: string): CSSProperties => ({ display: "inline-flex", alignItems: "center", gap: 14, border: `2px solid ${border}`, color, borderRadius: 999, padding: "6px 30px 6px 10px" });

  return (
    <div className="w-root">
      <style>{CSS}</style>

      <header style={{ maxWidth: 1280, margin: "0 auto", padding: "22px 32px", display: "flex", flexWrap: "wrap", gap: 16, alignItems: "center", justifyContent: "space-between" }}>
        <a href="#top" onClick={jump("top")} style={{ display: "flex", alignItems: "center", gap: 10, textDecoration: "none", color: "#F4F4F6" }}>
          <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><rect width="30" height="30" rx="8" fill="#C8F169" /><path d="M7 17 Q15 5 23 17 Z" fill="#0C0C10" /><path d="M6 15 C3 12 2 11 1 12 C3 14 4 15 6 16 Z" fill="#0C0C10" /><circle cx="22" cy="8" r="4" fill="#FF8A3C" /></svg>
          <span className="w-anton" style={{ fontSize: 24 }}>Hermes Desk</span>
        </a>
        <nav style={{ display: "flex", flexWrap: "wrap", gap: 28, fontSize: 14 }}>
          <a href="#desks" onClick={jump("desks")} style={navLink}>Desks</a>
          <a href="#archive" onClick={jump("archive")} style={navLink}>Evidence</a>
          <a href="#control" onClick={jump("control")} style={navLink}>Your control</a>
          <a href="#briefing" onClick={jump("briefing")} style={navLink}>Briefing</a>
        </nav>
        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <span className="w-mono" style={{ fontSize: 11, color: "#A1A1AA", display: "flex", alignItems: "center", gap: 8 }}><span style={{ width: 8, height: 8, borderRadius: "50%", background: "#C8F169" }} />Running on your Mac</span>
          <Link to={first ? "/setup" : "/"} style={{ background: "#C8F169", color: "#0C0C10", textDecoration: "none", fontWeight: 600, fontSize: 14, padding: "12px 20px", borderRadius: 999 }}>{first ? "Set up Hermes" : "Open mission control"}</Link>
        </div>
      </header>

      <section id="top" style={{ position: "relative", maxWidth: 1280, margin: "0 auto", padding: "40px 32px 72px", display: "flex", flexDirection: "column", alignItems: "center", textAlign: "center" }}>
        <div style={{ position: "absolute", inset: 0, pointerEvents: "none" }} aria-hidden="true">
          {STARS.map(([l, t, s, c, o], i) => <div key={i} style={{ position: "absolute", left: l, top: t, width: s, height: s, borderRadius: "50%", background: c, opacity: o }} />)}
          <div className="w-comet" style={{ position: "absolute", left: "78%", top: "20%", width: 120, height: 3, borderRadius: 3, background: "linear-gradient(90deg,rgba(255,138,60,0),#FF8A3C)" }} />
          <div className="w-comet" style={{ position: "absolute", left: "6%", top: "30%", width: 90, height: 3, borderRadius: 3, background: "linear-gradient(90deg,rgba(200,241,105,0),#C8F169)" }} />
        </div>

        <p className="w-mono" style={{ margin: "0 0 22px", color: "#C8F169", display: "flex", alignItems: "center", gap: 10 }}><span style={{ width: 7, height: 7, borderRadius: "50%", background: "#C8F169" }} />Your personal Hermes agent · Gmail · WhatsApp · LinkedIn · Papers</p>
        <h1 className="w-anton" style={{ margin: 0, fontSize: "clamp(52px,7.6vw,112px)" }}>Your personal<br />intelligence agent<br /><span style={{ color: "#C8F169" }}>that reads ahead.</span></h1>
        <p style={{ maxWidth: 620, margin: "24px 0 0", fontSize: 18, lineHeight: 1.55, color: "#C9C9D1" }}>It finds the internships, labs and people worth your time, keeps the receipts for every claim, and drafts the next move. Nothing leaves until you approve it.</p>

        <div style={{ position: "relative", marginTop: 36, width: "100%", maxWidth: 820, display: "flex", flexDirection: "column", alignItems: "center" }}>
          {ORBITS.map((o) => (
            <div key={o.title} className="w-orbit w-float" style={{ position: "absolute", ...o.pos, width: o.width, textAlign: "left", background: "#16161C", border: "1px solid #26262E", borderRadius: 16, padding: "14px 16px", animationDelay: o.delay }}>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <span className="w-mono" style={{ fontSize: 10, background: o.tagBg, color: "#0C0C10", padding: "3px 8px", borderRadius: 999 }}>{o.tag}</span>
                {o.meta && <span className="w-mono" style={{ fontSize: 10, color: "#A1A1AA" }}>{o.meta}</span>}
              </div>
              <div style={{ marginTop: 8, fontWeight: 600, fontSize: 14 }}>{o.title}</div>
              <div style={{ fontSize: 12, color: "#A1A1AA", marginTop: 2 }}>{o.sub}</div>
            </div>
          ))}

          <svg width="420" height="330" viewBox="0 0 520 410" role="img" aria-label="Hermes, a winged messenger helmet holding the console" style={{ maxWidth: "100%", height: "auto" }}>
            <path d="M260 96 L260 54" stroke="#C8F169" strokeWidth="6" strokeLinecap="round" />
            <circle cx="260" cy="44" r="14" fill="#FF8A3C" />
            <path d="M226 30 Q260 2 294 30" stroke="#C8F169" strokeWidth="5" fill="none" strokeLinecap="round" />
            <path d="M206 18 Q260 -26 314 18" stroke="#C8F169" strokeWidth="4" fill="none" strokeLinecap="round" opacity=".5" />
            <path d="M150 214 C 95 168, 40 140, 6 156 C 44 172, 64 186, 76 200 C 40 198, 16 210, 8 230 C 56 224, 100 222, 146 226 Z" fill="#F3B4FF" />
            <path d="M30 160 L120 205 M24 222 L120 218" stroke="#0C0C10" strokeWidth="4" opacity=".35" />
            <path d="M370 214 C 425 168, 480 140, 514 156 C 476 172, 456 186, 444 200 C 480 198, 504 210, 512 230 C 464 224, 420 222, 374 226 Z" fill="#F3B4FF" />
            <path d="M490 160 L400 205 M496 222 L400 218" stroke="#0C0C10" strokeWidth="4" opacity=".35" />
            <circle cx="260" cy="244" r="122" fill="#5361FF" />
            <path d="M134 230 Q260 52 386 230 Z" fill="#C8F169" />
            <rect x="104" y="220" width="312" height="28" rx="14" fill="#A9D74C" />
            <rect x="168" y="268" width="184" height="40" rx="20" fill="#0C0C10" />
            <circle cx="222" cy="288" r="10" fill="#FF8A3C" />
            <circle cx="298" cy="288" r="10" fill="#FF8A3C" />
            <rect x="150" y="350" width="220" height="70" rx="32" fill="#8C97FF" />
          </svg>

          <div style={{ position: "relative", width: "100%", marginTop: -34 }}>
            <div className="w-hands" aria-hidden="true" style={{ position: "absolute", left: -18, top: -16, width: 58, height: 46, borderRadius: 18, background: "#8C97FF", border: "4px solid #0C0C10" }} />
            <div className="w-hands" aria-hidden="true" style={{ position: "absolute", right: -18, top: -16, width: 58, height: 46, borderRadius: 18, background: "#8C97FF", border: "4px solid #0C0C10" }} />
            <div style={{ background: "#101015", border: "2px solid #C8F169", borderRadius: 22, padding: "30px 30px 24px", boxShadow: "0 0 0 8px rgba(200,241,105,.07)", textAlign: "left" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
                <h2 className="w-anton" style={{ margin: 0, fontSize: 40, color: "#C8F169" }}>What shall we explore today?<span className="w-blink" style={{ display: "inline-block", width: 14, height: 34, background: "#C8F169", marginLeft: 10, verticalAlign: -4 }} /></h2>
                <span className="w-mono" style={{ fontSize: 11, color: "#A1A1AA" }}>Hermes · your model · local</span>
              </div>
              <form style={{ marginTop: 20, display: "flex", gap: 10, flexWrap: "wrap" }} onSubmit={(e) => { e.preventDefault(); ask(); }}>
                <label htmlFor="ask" style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clip: "rect(0 0 0 0)" }}>Ask Hermes</label>
                <input id="ask" type="text" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find quant research internships closing this week and who I know there"
                  style={{ flex: "1 1 380px", minWidth: 0, background: "#0C0C10", border: "1px solid #33333D", borderRadius: 14, padding: "16px 18px", color: "#F4F4F6", font: "15px Inter,sans-serif" }} />
                <button type="submit" disabled={busy || !q.trim()} style={{ background: "#C8F169", color: "#0C0C10", border: 0, borderRadius: 14, padding: "0 26px", minHeight: 52, font: "600 15px Inter,sans-serif", cursor: "pointer", opacity: busy ? 0.6 : 1 }}>{busy ? "Asking…" : "Ask"}</button>
              </form>
              <div style={{ marginTop: 16, display: "flex", flexWrap: "wrap", gap: 10 }}>
                {chips.map(([label, go]) => <button key={label} type="button" className="w-mono w-chip" onClick={go}>{label}</button>)}
              </div>
              {answer && <div style={{ marginTop: 16, background: "#0C0C10", border: "1px solid #26262E", borderRadius: 14, padding: 16, whiteSpace: "pre-wrap", fontSize: 14, lineHeight: 1.6 }}>{answer}</div>}
            </div>
          </div>
        </div>
      </section>

      <section id="briefing" style={{ background: "#E8E8E3", color: "#0C0C10" }}>
        <div style={{ maxWidth: 1280, margin: "0 auto", padding: "44px 32px 36px" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
            <span className="w-mono" style={{ display: "flex", alignItems: "center", gap: 10, fontWeight: 500 }}><svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true"><circle cx="11" cy="11" r="9" fill="none" stroke="#0C0C10" strokeWidth="2" /><path d="M11 6v5l3 2" stroke="#0C0C10" strokeWidth="2" fill="none" strokeLinecap="round" /></svg>Next morning briefing · on WhatsApp</span>
            <span className="w-mono" style={{ color: "#3F3F46" }}>deadlines · priority mail · new openings · today’s reads</span>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(3,minmax(0,1fr))", gap: 12, marginTop: 22 }}>
            <span className="w-mono" style={{ color: "#3F3F46" }}>hours</span><span className="w-mono" style={{ color: "#3F3F46" }}>minutes</span><span className="w-mono" style={{ color: "#3F3F46", textAlign: "right" }}>silent if nothing’s new</span>
          </div>
          <div className="w-anton" style={{ fontSize: "clamp(120px,22vw,300px)", lineHeight: 0.86, marginTop: 6, letterSpacing: "-.01em" }}>07<span className="w-blink">:</span>30</div>
        </div>
      </section>

      <section style={{ maxWidth: 1280, margin: "0 auto", padding: "110px 32px 70px" }}>
        <h2 className="w-anton" style={{ margin: 0, fontSize: "clamp(44px,6.6vw,96px)", display: "flex", flexDirection: "column", gap: 14 }}>
          <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 18 }}>Beyond
            <span style={pill("#F4F4F6")}><svg width="70" height="70" viewBox="0 0 70 70" aria-hidden="true"><circle cx="35" cy="35" r="33" fill="#FF8A3C" /><path d="M18 26h34v20H18z" fill="#0C0C10" /><path d="M18 26l17 12 17-12" stroke="#FF8A3C" strokeWidth="3" fill="none" /></svg>your index,</span>
          </span>
          <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 18, paddingLeft: "8%" }}>
            <span style={pill("#C8F169", "#C8F169")}><svg width="70" height="70" viewBox="0 0 70 70" aria-hidden="true"><circle cx="35" cy="35" r="33" fill="#C8F169" /><path d="M22 36l9 9 18-20" stroke="#0C0C10" strokeWidth="6" fill="none" strokeLinecap="round" /></svg>ahead of your deadlines,</span>
          </span>
          <span style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 18, paddingLeft: "16%" }}>always in
            <span style={pill("#8C97FF", "#8C97FF")}><svg width="70" height="70" viewBox="0 0 70 70" aria-hidden="true"><circle cx="35" cy="35" r="33" fill="#8C97FF" /><rect x="22" y="16" width="26" height="36" rx="4" fill="#0C0C10" /><path d="M27 26h16M27 33h16M27 40h10" stroke="#8C97FF" strokeWidth="3" /></svg>your corner.</span>
          </span>
        </h2>
      </section>

      <section id="archive" style={{ maxWidth: 1280, margin: "0 auto", padding: "30px 32px 90px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-end", gap: 24, flexWrap: "wrap" }}>
          <div>
            <p className="w-mono" style={{ margin: 0, color: "#A1A1AA" }}>The evidence archive</p>
            <h2 className="w-anton" style={{ margin: "10px 0 0", fontSize: 64 }}>Intelligence<br />you can trace.</h2>
          </div>
          <p style={{ maxWidth: 440, margin: 0, color: "#C9C9D1", fontSize: 16, lineHeight: 1.55 }}>Explore the evidence behind Hermes's recommendations. From original emails and career listings to research publications and your own experience, every supported claim remains connected to its source. Verified opportunities and potential leads are clearly distinguished.</p>
        </div>

        <div role="tablist" aria-label="Evidence drawers" style={{ marginTop: 40, display: "flex", flexWrap: "wrap", gap: 6, alignItems: "flex-end", paddingLeft: 18 }}>
          {DRAWERS.map((t, i) => (
            <button key={t.label} type="button" role="tab" aria-selected={i === sel} onClick={() => setSel(i)} className="w-serif"
              style={{ border: 0, cursor: "pointer", fontSize: 20, color: t.color === "#5361FF" ? "#F4F4F6" : "#0C0C10", background: t.color, borderRadius: "16px 16px 0 0", padding: `12px 24px ${i === sel ? 22 : 12}px`, minHeight: 48, textDecoration: i === sel ? "underline" : "none" }}>{t.label}</button>
          ))}
        </div>
        <div style={{ background: d.color, borderRadius: 22, padding: 34, display: "flex", flexWrap: "wrap", gap: 28, alignItems: "flex-start" }}>
          <article style={{ flex: "999 1 560px", minWidth: 0, background: "#E8E8E3", color: "#0C0C10", borderRadius: 6, padding: "34px 38px", position: "relative" }}>
            <div style={{ display: "flex", justifyContent: "space-between", gap: 16, flexWrap: "wrap" }}>
              <span className="w-mono" style={{ fontSize: 11, color: "#52525B" }}>{d.kind}</span>
              <span className="w-mono" style={{ fontSize: 11, border: "1px solid #0C0C10", padding: "4px 8px" }}>File {d.file}</span>
            </div>
            <h3 className="w-serif" style={{ margin: "14px 0 4px", fontSize: 52, lineHeight: 1 }}>{d.title}</h3>
            <p style={{ margin: 0, fontSize: 16, color: "#3F3F46" }}>{d.org}</p>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(2,minmax(0,1fr))", gap: "16px 28px", marginTop: 26 }}>
              {d.fields.map(([k, v]) => (
                <div key={k} style={{ borderTop: "1px solid #B9B9B1", paddingTop: 10 }}><div className="w-mono" style={{ fontSize: 10, color: "#52525B" }}>{k}</div><div style={{ marginTop: 4, fontSize: 15, fontWeight: 500 }}>{v}</div></div>
              ))}
            </div>
            <div style={{ position: "absolute", right: 30, bottom: 26, width: 118, height: 118, borderRadius: "50%", border: `3px solid ${d.stampColor}`, color: d.stampColor, display: "flex", alignItems: "center", justifyContent: "center", textAlign: "center", transform: "rotate(-12deg)" }}>
              <span className="w-mono" style={{ fontSize: 11, lineHeight: 1.4, fontWeight: 500 }}>{d.stamp}</span>
            </div>
            <div style={{ height: 110 }} />
          </article>
          <aside style={{ flex: "1 1 300px", minWidth: 0, background: "#FFE98A", color: "#0C0C10", padding: "22px 22px 26px", transform: "rotate(1.5deg)", boxShadow: "0 10px 0 rgba(0,0,0,.18)" }}>
            <div className="w-anton" style={{ fontSize: 30 }}>Source slip</div>
            <div className="w-mono" style={{ fontSize: 10, marginTop: 14, color: "#3F3F46" }}>From</div>
            <div style={{ fontSize: 14, marginTop: 3, wordBreak: "break-word" }}>{d.src}</div>
            <div className="w-mono" style={{ fontSize: 10, marginTop: 14, color: "#3F3F46" }}>Retrieved</div>
            <div style={{ fontSize: 14, marginTop: 3 }}>{d.when}</div>
            <div className="w-mono" style={{ fontSize: 10, marginTop: 14, color: "#3F3F46" }}>Quote found on page</div>
            <p className="w-serif" style={{ fontSize: 22, lineHeight: 1.2, margin: "6px 0 0" }}>“{d.quote}”</p>
            <div className="w-mono" style={{ fontSize: 10, marginTop: 16, borderTop: "1px dashed #0C0C10", paddingTop: 10 }}>{d.hash}</div>
          </aside>
        </div>
      </section>

      <section id="desks" style={{ maxWidth: 1280, margin: "0 auto", padding: "40px 32px 90px" }}>
        <h2 className="w-anton" style={{ margin: 0, fontSize: 64 }}>Three desks.<br /><span style={{ color: "#C8F169" }}>One messenger.</span></h2>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(300px,1fr))", gap: 16, marginTop: 36 }}>
          {[
            { to: "/opportunities", title: "Apply Desk", body: "Finds openings in mail, career pages and labs, merges duplicates, checks eligibility, and drafts letters whose every claim points to your evidence.",
              icon: <svg width="64" height="56" viewBox="0 0 64 56" aria-hidden="true"><rect x="4" y="14" width="56" height="38" rx="8" fill="#5361FF" /><rect x="22" y="6" width="20" height="12" rx="3" fill="none" stroke="#5361FF" strokeWidth="4" /><circle cx="32" cy="33" r="8" fill="#FFD84D" /></svg> },
            { to: "/inbox", title: "Reply Desk", body: "Drafts replies from the thread and your calendar, blocks sending while something asked for is missing, and times follow-ups to each person’s habits.",
              icon: <svg width="64" height="56" viewBox="0 0 64 56" aria-hidden="true"><path d="M4 8h34v22H18l-8 8v-8H4z" fill="#FF8A3C" /><path d="M26 22h34v22h-6v8l-8-8H26z" fill="#5361FF" /><circle cx="43" cy="33" r="4" fill="#F3B4FF" /></svg> },
            { to: "/people", title: "Network Desk", body: "Knows who you have actually written to, ranks contacts for an opening with reasons, and drafts outreach that cites a real connection.",
              icon: <svg width="64" height="56" viewBox="0 0 64 56" aria-hidden="true"><circle cx="32" cy="28" r="10" fill="#C8F169" /><circle cx="10" cy="12" r="7" fill="#F3B4FF" /><circle cx="54" cy="12" r="7" fill="#8C97FF" /><circle cx="12" cy="46" r="7" fill="#FFD84D" /><circle cx="52" cy="46" r="7" fill="#FF8A3C" /></svg> },
          ].map((k) => (
            <Link key={k.title} to={k.to} style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 22, padding: 28, color: "#F4F4F6", textDecoration: "none" }}>
              {k.icon}
              <h3 style={{ margin: "18px 0 8px", fontSize: 22 }}>{k.title}</h3>
              <p style={{ margin: 0, color: "#C9C9D1", lineHeight: 1.55, fontSize: 15 }}>{k.body}</p>
            </Link>
          ))}
        </div>
      </section>

      <section id="control" style={{ maxWidth: 1280, margin: "0 auto", padding: "0 32px 100px" }}>
        <div style={{ background: "#C8F169", color: "#0C0C10", borderRadius: 28, padding: 48, display: "flex", flexWrap: "wrap", gap: 32, justifyContent: "space-between", alignItems: "flex-end" }}>
          <div style={{ flex: "1 1 480px" }}>
            <h2 className="w-anton" style={{ margin: 0, fontSize: "clamp(48px,7vw,96px)" }}>Nothing leaves<br />without you.</h2>
            <p style={{ margin: "18px 0 0", maxWidth: 560, fontSize: 17, lineHeight: 1.55 }}>Approval is tied to the exact recipient, words and attachments. Edit anything and it asks again. Approvals expire after 24 hours, and on WhatsApp Hermes has no terminal to go around them.</p>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
            <Link to="/outbox" style={{ background: "#0C0C10", color: "#C8F169", fontWeight: 600, borderRadius: 999, padding: "14px 22px", textDecoration: "none" }}>Approve &amp; send</Link>
            <Link to="/outbox" style={{ border: "2px solid #0C0C10", color: "#0C0C10", fontWeight: 600, borderRadius: 999, padding: "12px 22px", textDecoration: "none" }}>Edit</Link>
            <Link to="/outbox" style={{ border: "2px solid #0C0C10", color: "#0C0C10", fontWeight: 600, borderRadius: 999, padding: "12px 22px", textDecoration: "none" }}>Reject</Link>
          </div>
        </div>
      </section>

      <footer style={{ borderTop: "1px solid #26262E" }}>
        <div style={{ maxWidth: 1280, margin: "0 auto", padding: "26px 32px", display: "flex", flexWrap: "wrap", gap: 16, justifyContent: "space-between" }}>
          <span className="w-mono" style={{ fontSize: 11, color: "#A1A1AA" }}>Built on Hermes Agent · runs locally · your data stays on your Mac</span>
          <span className="w-mono" style={{ fontSize: 11, color: "#A1A1AA" }}>Sample data shown</span>
        </div>
      </footer>
    </div>
  );
}
