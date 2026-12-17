import { Fragment, ReactNode, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, useApi, sender } from "../api";
import { ErrorBox, Loading, useToast } from "../components/ui";

const HOLES = [
  { key: "needs", label: "Needs you", color: "#FF8A3C", hint: "a question, request or date aimed at you" },
  { key: "waiting", label: "Waiting on them", color: "#8C97FF", hint: "you asked, they have not answered" },
  { key: "dates", label: "Dates and deadlines", color: "#F3B4FF", hint: "found in your mail, later changes applied" },
  { key: "reading", label: "Reading", color: "#5361FF", hint: "newsletters split into single reads" },
] as const;

const N = ({ n }: { n: number }) => (
  <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", width: 18, height: 18, borderRadius: "50%", background: "#0C0C10", color: "#E8E8E3", fontSize: 10, fontWeight: 700, margin: "0 4px", verticalAlign: 2 }}>{n}</span>
);

export default function Inbox() {
  const [params, setParams] = useSearchParams();
  const hole = params.get("hole") || (params.get("read") ? "reading" : "needs");
  const threadId = params.get("thread");
  const readId = params.get("read");
  const view = params.get("view") || "rack";
  const { data, error, loading, reload } = useApi<any>("/api/inbox");
  const holeIdx = Math.max(0, HOLES.findIndex((h) => h.key === hole));
  const cur = HOLES[holeIdx];
  const nav = useNavigate();

  // open the first letter of the chosen pigeonhole when nothing is open
  useEffect(() => {
    if (!data || threadId || readId) return;
    const first = hole === "needs" ? data.needs[0]?.thread_id : hole === "waiting" ? data.waiting[0]?.thread_id
      : hole === "dates" ? data.dates[0]?.thread_id : null;
    const firstRead = hole === "reading" ? data.reading.groups?.[0]?.items?.[0]?.item_id : null;
    if (first) setParams({ hole, thread: first }, { replace: true });
    else if (firstRead) setParams({ hole, read: firstRead }, { replace: true });
  }, [data, hole]); // eslint-disable-line react-hooks/exhaustive-deps

  const tab = (key: string, label: string, onClick: () => void) => (
    <button type="button" onClick={onClick} style={{ background: "none", border: 0, cursor: "pointer", font: "15px Inter,sans-serif", color: view === key ? "#F4F4F6" : "#A1A1AA", fontWeight: view === key ? 600 : 400, padding: "10px 0", borderBottom: view === key ? "3px solid #FF8A3C" : "3px solid transparent" }}>{label}</button>
  );

  return (
    <div className="page" style={{ gap: 20 }}>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">Sorted by what you need to do, not when it arrived</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Inbox</h1>
        </div>
        <nav aria-label="Inbox views" style={{ display: "flex", gap: 26, borderBottom: "1px solid #26262E" }}>
          {tab("rack", "Sorting rack", () => setParams({ hole }))}
          {tab("promises", "Promises", () => { setParams({ hole, view: "promises" }); setTimeout(() => document.getElementById("promises")?.scrollIntoView({ behavior: "smooth" }), 50); })}
          {tab("drafts", "Drafts", () => nav("/outbox"))}
        </nav>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {loading && !data && <Loading what="Sorting your mail" />}
      {data && (
        <>
          <div id="sort" style={{ display: "flex", flexWrap: "wrap", gap: 18, alignItems: "flex-start" }}>
            <div style={{ flex: "1 1 340px", minWidth: 0, display: "flex", flexDirection: "column", gap: 14 }}>
              <div style={{ background: "#1A1A21", border: "6px solid #26262E", borderRadius: 18, padding: 10, display: "grid", gridTemplateColumns: "repeat(2,minmax(0,1fr))", gap: 10 }} role="tablist" aria-label="Pigeonholes">
                {HOLES.map((h, i) => (
                  <button key={h.key} type="button" role="tab" aria-selected={i === holeIdx} onClick={() => setParams({ hole: h.key })}
                    style={{ cursor: "pointer", textAlign: "left", background: "#0C0C10", border: `2px solid ${i === holeIdx ? h.color : "#26262E"}`, borderRadius: 10, padding: "14px 14px 12px", color: "#F4F4F6", minHeight: 150, display: "flex", flexDirection: "column", justifyContent: "space-between" }}>
                    <span style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", width: "100%" }}><span className="serif" style={{ fontSize: 21, lineHeight: 1.05 }}>{h.label}</span><span className="anton" style={{ fontSize: 34, color: h.color }}>{data.counts[h.key]}</span></span>
                    <span aria-hidden="true" style={{ display: "flex", flexDirection: "column", gap: 3, marginTop: 12, width: "100%" }}>
                      {data.counts[h.key] > 0 && <span style={{ height: 7, borderRadius: 2, background: h.color, width: "92%" }} />}
                      {data.counts[h.key] > 1 && <span style={{ height: 7, borderRadius: 2, background: h.color, opacity: 0.65, width: "84%", marginLeft: "6%" }} />}
                      {data.counts[h.key] > 2 && <span style={{ height: 7, borderRadius: 2, background: h.color, opacity: 0.35, width: "78%", marginLeft: "3%" }} />}
                    </span>
                  </button>
                ))}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                <div className="mono" style={{ color: "#8A8A94" }}>{cur.label} · {cur.hint}</div>
                <Letters hole={cur.key} color={cur.color} data={data} selected={threadId || readId} onOpen={(k, id) => setParams({ hole: cur.key, [k]: id })} />
              </div>
            </div>
            <div style={{ flex: "1.7 1 520px", minWidth: 0, display: "flex", flexDirection: "column", gap: 14 }}>
              {threadId ? <Letter threadId={threadId} reasons={data.needs.find((m: any) => m.thread_id === threadId)?.reasons ?? []} />
                : readId ? <ReadPage itemId={readId} />
                : <article style={{ background: "#E8E8E3", color: "#52525B", borderRadius: 6, padding: "26px 28px" }} className="serif"><span style={{ fontSize: 22 }}>Nothing in this pigeonhole yet.</span></article>}
            </div>
          </div>
          <Promises p={data.promises} waiting={data.waiting} changes={data.changes} />
        </>
      )}
    </div>
  );
}

function Card({ border, from, when, subject, why, color, onClick }: { border: string; from: string; when: string; subject: string; why: ReactNode; color: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} style={{ textAlign: "left", cursor: "pointer", background: "#16161C", border: `1px solid ${border}`, borderRadius: 14, padding: "12px 14px", color: "#F4F4F6", font: "inherit" }}>
      <div className="between" style={{ gap: 8 }}><span style={{ fontWeight: 600, fontSize: 14 }}>{from}</span><span className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>{when}</span></div>
      <div style={{ fontSize: 14, marginTop: 3 }}>{subject}</div>
      <div style={{ fontSize: 12, color, marginTop: 4 }}>{why}</div>
    </button>
  );
}

function Letters({ hole, color, data, selected, onOpen }: { hole: string; color: string; data: any; selected: string | null; onOpen: (k: "thread" | "read", id: string) => void }) {
  const toast = useToast();
  const b = (id: string) => (selected === id ? color : "#26262E");
  const short = (d: string) => (d || "").slice(5, 16);
  if (hole === "needs") return data.needs.length ? <>{data.needs.slice(0, 12).map((m: any) => (
    <Card key={m.message_id} border={b(m.thread_id)} from={sender(m.from)} when={short(m.date)} subject={m.subject || "(no subject)"} why={m.reasons?.[0]} color={color} onClick={() => onOpen("thread", m.thread_id)} />
  ))}</> : <p className="muted" style={{ fontSize: 14 }}>Nothing needs you right now.</p>;
  if (hole === "waiting") return data.waiting.length ? <>{data.waiting.map((w: any) => (
    <Card key={w.message_id} border={b(w.thread_id)} from={`To ${w.to}`} when={short(w.sent)} subject={w.subject} why={`Waiting ${w.days_waiting} days`} color={color} onClick={() => onOpen("thread", w.thread_id)} />
  ))}</> : <p className="muted" style={{ fontSize: 14 }}>No one owes you a reply.</p>;
  if (hole === "dates") {
    const ics = async () => {
      try { const r = await api("/api/deadlines/ics", { method: "POST" }); toast(r.ok ? `Saved ${r.events} dates to ${r.file}. ${r.how}` : r.error); }
      catch (e: any) { toast(e.message); }
    };
    return <>{data.dates.length ? data.dates.map((d: any) => (
      <Card key={d.deadline_id} border={b(d.thread_id)} from={sender(d.from)} when={d.due} subject={d.subject}
        why={`${d.kind} in ${Math.max(0, Math.round(d.days_left))} days${d.changed_from?.length ? ` · moved from ${d.changed_from.join(", ")}` : ""}${d.on_calendar ? " · on calendar" : ""}`} color={color} onClick={() => onOpen("thread", d.thread_id)} />
    )) : <p className="muted" style={{ fontSize: 14 }}>No dates in the next 30 days.</p>}
      <button className="btn sm" style={{ alignSelf: "flex-start" }} onClick={ics}>Export dates as .ics</button></>;
  }
  const items = (data.reading.groups ?? []).flatMap((g: any) => g.items.map((r: any) => ({ ...r, topic: g.topic })));
  return items.length ? <>{items.map((r: any) => (
    <Card key={r.item_id} border={b(r.item_id)} from={r.source} when={r.topic} subject={r.title} why={`${r.minutes ?? "?"} min read${r.risky ? " · careful" : ""}`} color={color} onClick={() => onOpen("read", r.item_id)} />
  ))}</> : <p className="muted" style={{ fontSize: 14 }}>No newsletters to read yet.</p>;
}

/* What the latest message asks of you, found in its own sentences. */
const ASK = /\?|\b(please|kindly|could you|can you|would you|let (us|me) know|like to know|whether you|share|send|confirm|submit|fill|complete|reply|availability|available)\b/i;
function asks(text: string): string[] {
  const body = (text || "").split(/\n\s*On .{5,80}wrote:|\n-{2,}\s*Original/i)[0];
  const joined = body.replace(/([^.?!:;\n])[ \t]*\n(?![ \t]*\n|[ \t]*([-*•]|\d+[.)])\s)[ \t]*/g, "$1 ");   // undo hard line wraps
  return (joined.match(/[^.?!\n]+[.?!]?/g) || []).map((s) => s.trim()).filter((s) => s.length > 12 && s.length < 260 && ASK.test(s)).slice(0, 4);
}
function noteFor(s: string): string {
  if (/\b(cv|resume|résumé|transcript|document|attach\w*|portfolio|form|sheet|file)\b/i.test(s) && /\b(send|share|attach\w*|submit|upload|forward|provide|fill|sign)\b/i.test(s)) return "Asks for a file or form. Check which version you send.";
  if (/\b(availability|are you (free|available)|when (can|are|would|could) you|time ?slots?|what time|suits? you|(schedule|book|arrange|set up) (a|the)? ?(call|meeting|chat|interview))\b/i.test(s)) return "Asks for a time. Check your calendar before you answer.";
  if (/\?\s*$/.test(s)) return "A direct question. Answer it in one line.";
  return "A request aimed at you.";
}

function Letter({ threadId, reasons }: { threadId: string; reasons: string[] }) {
  const { data, error, loading } = useApi<any>(`/api/thread/${encodeURIComponent(threadId)}`);
  const { data: ready } = useApi<any>(`/api/readiness/${encodeURIComponent(threadId)}`);
  const toast = useToast();
  const nav = useNavigate();
  const [resolved, setResolved] = useState<number[]>([]);
  const [tone, setTone] = useState(0);
  const [reply, setReply] = useState("");
  const [busy, setBusy] = useState<"" | "save" | "ask">("");
  useEffect(() => setReply(""), [threadId]);
  if (loading) return <Loading what="Opening the letter" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return null;
  const msgs = data.messages;
  const last = [...msgs].reverse().find((m: any) => m.from !== "you") ?? msgs[msgs.length - 1];
  const items: any[] = ready?.ok && ready.message_id === last.message_id ? ready.asks : asks(last.untrusted_text).map((a, i) => ({ n: i + 1, sentence: a, status: "needs_you", question: noteFor(a) }));
  const found = items.map((a) => a.sentence);
  const open = items.filter((a) => a.status === "needs_you" && !resolved.includes(a.n));
  const fromAddr = (last.from.match(/<([^>]+)>/) || [, last.from])[1];
  const body = (last.untrusted_text || "").split(/\n\s*On .{5,80}wrote:/)[0].trim();
  const paras = body.split(/\n\s*\n/).slice(0, 8);
  const mark = (p: string) => {
    const parts: ReactNode[] = [];
    let rest = p;
    found.forEach((a, i) => {
      // The sentence may cross a line break in the letter, so spaces match any whitespace.
      const rx = new RegExp(a.trim().replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+"));
      const m = rx.exec(rest);
      if (m) { parts.push(rest.slice(0, m.index), <Fragment key={i}><mark>{m[0]}</mark><N n={i + 1} /></Fragment>); rest = rest.slice(m.index + m[0].length); }
    });
    parts.push(rest);
    return parts;
  };
  const tones = ["Formal", "Warm", "Short"];
  const save = async () => {
    setBusy("save");
    const blockers = open.map((a) => `${a.n}. ${a.question ?? "Check this"} (${a.sentence.slice(0, 80)})`);
    try { const r = await api("/api/drafts", { body: { body: reply, reply_to_message_id: last.message_id, blockers } }); toast(r.ok ? (blockers.length ? `In your outbox with ${blockers.length} open item${blockers.length > 1 ? "s" : ""} to check before sending.` : "In your outbox. Nothing is sent until you approve it.") : r.error ?? "Could not save."); if (r.ok) setReply(""); }
    catch (e: any) { toast(e.message); }
    finally { setBusy(""); }
  };
  const draft = async () => {
    setBusy("ask");
    try {
      const facts = items.filter((a) => a.status === "ready").map((a) => `${a.n}: ${a.answer}`).join("; ");
      const r = await api("/api/ask", { body: { question: `Draft a ${tones[tone].toLowerCase()} reply in my style to message ${last.message_id} in email thread ${threadId}. Answer each thing it asks using only facts from my profile and this thread${facts ? ` (already found: ${facts})` : ""}; where something is missing, leave a clear [ ] gap instead of inventing it. Show me the text only; do not save or send it.` } });
      if (r.ok) setReply(r.answer); else toast(r.error);
    } catch (e: any) { toast(e.message); }
    finally { setBusy(""); }
  };
  return (
    <>
      <article style={{ background: "#E8E8E3", color: "#0C0C10", borderRadius: 6, padding: "26px 28px", display: "flex", flexWrap: "wrap", gap: 22 }}>
        <div style={{ flex: "3 1 300px", minWidth: 0 }}>
          <div className="mono" style={{ fontSize: 10, color: "#52525B" }}>From {sender(last.from)} · {last.date}{data.total_messages > 1 ? ` · ${data.total_messages} in thread` : ""}</div>
          <h2 style={{ margin: "8px 0 14px", fontSize: 22 }}>{data.subject || "(no subject)"}</h2>
          {(last.risk === "medium" || last.risk === "high") && <p className="mono" style={{ color: "#B4530A", margin: "0 0 10px" }}>Careful: this message looks risky</p>}
          {paras.map((p: string, i: number) => <p key={i} style={{ margin: "0 0 12px", fontSize: 15, lineHeight: 1.7, whiteSpace: "pre-wrap" }}>{mark(p)}</p>)}
          <a href={last.gmail_url} target="_blank" rel="noreferrer" style={{ fontSize: 12, color: "#3730A3" }}>Open in Gmail</a>
        </div>
        <aside style={{ flex: "1 1 200px", minWidth: 0, borderLeft: "1px solid #B9B9B1", paddingLeft: 18, display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="mono" style={{ fontSize: 10, color: "#52525B" }}>Hermes’ notes in the margin</div>
          {items.map((a) => (
            <div key={a.n}><N n={a.n} /><span className="mono" style={{ fontSize: 9, color: a.status === "ready" ? "#1E7A2E" : "#B4530A", marginLeft: 4 }}>{a.status === "ready" ? "ready" : "needs you"}</span>
              <span className="serif" style={{ fontSize: 19, lineHeight: 1.2, display: "block", marginTop: 4 }}>{a.status === "ready" ? a.answer : `${a.question ?? noteFor(a.sentence)}${a.why ? ` ${a.why}` : ""}`}</span>
              {a.options?.length > 1 && <span style={{ fontSize: 12, display: "block", marginTop: 4 }}>Options: {a.options.join(" · ")}</span>}
            </div>
          ))}
          {reasons.slice(0, 2).map((r, i) => <span key={"r" + i} className="serif" style={{ fontSize: 17, lineHeight: 1.2, color: "#3F3F46" }}>{r}</span>)}
          {(data.dates ?? []).map((d: any) => <span key={d.deadline_id} style={{ fontSize: 13 }}><mark>{d.kind}: {d.due}</mark></span>)}
          {!found.length && !reasons.length && <span className="serif" style={{ fontSize: 19, color: "#52525B" }}>Nothing here asks you for anything.</span>}
        </aside>
      </article>

      <section style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 22, padding: 22 }}>
        <div className="between">
          <h3 className="anton" style={{ margin: 0, fontSize: 22 }}>Suggested reply</h3>
          <div role="group" aria-label="Tone" style={{ display: "flex", background: "#0C0C10", border: "1px solid #26262E", borderRadius: 999, padding: 3 }}>
            {tones.map((t, i) => <button key={t} type="button" onClick={() => setTone(i)} style={{ border: 0, borderRadius: 999, minHeight: 38, padding: "0 14px", font: "600 13px Inter,sans-serif", cursor: "pointer", background: tone === i ? "#C8F169" : "transparent", color: tone === i ? "#0C0C10" : "#C9C9D1" }}>{t}</button>)}
          </div>
        </div>
        <label htmlFor="reply" className="sr">Reply</label>
        <textarea id="reply" value={reply} onChange={(e) => setReply(e.target.value)} rows={reply ? 9 : 4} placeholder={`Write your reply, or let Hermes draft a ${tones[tone].toLowerCase()} one from your profile and this thread.`}
          style={{ width: "100%", marginTop: 14, background: "transparent", border: "1px dashed #33333D", borderRadius: 12, padding: 12, color: "#E4E4E7", font: "15px/1.7 Inter,sans-serif", resize: "vertical" }} />
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16, alignItems: "center", justifyContent: "space-between" }}>
          <span style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <span className="mono" style={{ fontSize: 10, color: open.length ? "#FF8A3C" : "#C8F169" }}>{open.length ? `${open.length} thing${open.length === 1 ? "" : "s"} left for you` : items.length ? "Everything asked is answered" : "Read before you send"}</span>
            {items.filter((a) => a.status === "needs_you").map((a) => (
              <label key={a.n} className="mono" style={{ fontSize: 10, display: "flex", gap: 4, alignItems: "center", color: "#C9C9D1" }}>
                <input type="checkbox" checked={resolved.includes(a.n)} onChange={(e) => setResolved(e.target.checked ? [...resolved, a.n] : resolved.filter((x) => x !== a.n))} />{a.n} handled
              </label>
            ))}
          </span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button type="button" className="btn" disabled={!!busy} onClick={draft}>{busy === "ask" ? "Hermes is writing…" : "Draft it for me"}</button>
            <button type="button" className="btn go" disabled={!reply.trim() || !!busy} onClick={save}>{busy === "save" ? "Saving…" : "Send to outbox"}</button>
            <button type="button" className="btn" onClick={() => nav(`/people?email=${encodeURIComponent(fromAddr)}`)}>Earlier emails with them</button>
          </div>
        </div>
      </section>
    </>
  );
}

function ReadPage({ itemId }: { itemId: string }) {
  const { data, error, loading } = useApi<any>(`/api/reads/${encodeURIComponent(itemId)}`);
  const toast = useToast();
  if (loading) return <Loading what="Opening" />;
  if (error) return <ErrorBox error={error} />;
  if (!data?.ok) return <ErrorBox error={data?.error ?? "Not found."} />;
  const keys: string[] = data.key_sentences ?? [];
  const fb = async (signal: string) => {
    try { await api("/api/reads-feedback", { body: { signal, item_id: itemId, source: data.source } }); toast("Noted. Tomorrow's reads will adjust."); }
    catch (e: any) { toast(e.message); }
  };
  return (
    <article style={{ background: "#E8E8E3", color: "#0C0C10", borderRadius: 6, padding: "26px 28px" }}>
      <div className="mono" style={{ fontSize: 10, color: "#52525B" }}>{data.source}{data.author ? ` · ${data.author}` : ""} · {data.kind}</div>
      <h2 className="serif" style={{ fontSize: 34, lineHeight: 1.1, margin: "8px 0 14px" }}>{data.title}</h2>
      {data.note && <p style={{ fontSize: 12, color: "#52525B" }}>{data.note}</p>}
      {(data.paragraphs ?? []).map((p: any) => <p key={p.id} style={{ fontSize: 15, lineHeight: 1.7 }}>{keys.some((k) => p.text.includes(k)) ? <mark>{p.text}</mark> : p.text}</p>)}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 16 }}>
        {data.url && <a className="btn sm dark" href={data.url} target="_blank" rel="noreferrer">Original</a>}
        <button className="btn sm dark" onClick={() => fb("like")}>Useful</button>
        <button className="btn sm dark" onClick={() => fb("skip")}>Not for me</button>
        <button className="btn sm dark" onClick={() => fb("less_from_source")}>Less from {data.source}</button>
      </div>
    </article>
  );
}

function Promises({ p, waiting, changes }: { p: any; waiting: any[]; changes?: any[] }) {
  const toast = useToast();
  const [hidden, setHidden] = useState<string[]>([]);
  const owe = (p?.i_owe ?? []).filter((o: any) => !hidden.includes(o.id));
  const owed = (p?.owed_to_me ?? []).filter((o: any) => !hidden.includes(o.id));
  const mark = async (id: string, state: string) => {
    try { const r = await api(`/api/obligations/${id}`, { body: { state } }); if (r.ok) setHidden([...hidden, id]); else toast(r.error); } catch (e: any) { toast(e.message); }
  };
  const tag = (o: any) => (o.state === "replied" ? "replied since" : o.overdue ? "overdue" : o.due ? `due ${o.due.slice(5, 16)}` : o.days_ago === 0 ? "today" : `${o.days_ago} days ago`);
  const row = (o: any, col: string, mine: boolean) => (
    <div key={o.id} style={{ borderTop: "1px solid #26262E", paddingTop: 10 }}>
      <div className="between" style={{ gap: 8 }}>
        <Link to={`/inbox?thread=${encodeURIComponent(o.thread_id)}`} style={{ fontWeight: 600, color: "#F4F4F6", textDecoration: "none" }}>{o.subject}</Link>
        <span className="mono" style={{ fontSize: 10, color: o.overdue ? "#FF8A3C" : o.state === "replied" ? "#C8F169" : col }}>{tag(o)}</span>
      </div>
      <div className="serif" style={{ fontSize: 17, color: "#A1A1AA", marginTop: 3 }}>“{o.sentence}” — {o.how === "they asked" ? o.said_by : o.how === "you asked" ? `you asked ${o.to}` : o.how === "they promised" ? o.owner : o.how === "you said they would" ? `you, about ${o.owner}` : "you"}, {o.when.slice(5, 10)}</div>
      {o.state_why && <div style={{ fontSize: 12, color: "#8A8A94", marginTop: 3 }}>{o.state_why}</div>}
      <div style={{ display: "flex", gap: 6, marginTop: 6 }}>
        <button type="button" className="btn sm" onClick={() => mark(o.id, "done")}>{mine ? "Done" : "Got it"}</button>
        <button type="button" className="btn sm" onClick={() => mark(o.id, "ignored")}>Not a promise</button>
      </div>
    </div>
  );
  return (
    <>
      <section id="promises" style={{ display: "flex", flexWrap: "wrap", border: "1px solid #26262E", borderRadius: 22, overflow: "hidden" }}>
        <div style={{ flex: "1 1 360px", padding: "22px 24px", background: "#16161C" }}>
          <div className="between"><h3 className="anton" style={{ margin: 0, fontSize: 22 }}>I owe</h3><span className="mono" style={{ color: "#FF8A3C" }}>{owe.length}</span></div>
          <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
            {owe.length === 0 && <p className="muted" style={{ fontSize: 14 }}>Nothing asked of you or promised by you in the last month is open.</p>}
            {owe.slice(0, 8).map((o: any) => row(o, "#FF8A3C", true))}
          </div>
        </div>
        <div style={{ width: 2, background: "repeating-linear-gradient(#33333D 0 8px,transparent 8px 14px)" }} aria-hidden="true" />
        <div style={{ flex: "1 1 360px", padding: "22px 24px", background: "#121218" }}>
          <div className="between"><h3 className="anton" style={{ margin: 0, fontSize: 22 }}>Owed to me</h3><span className="mono" style={{ color: "#8C97FF" }}>{owed.length}</span></div>
          <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
            {owed.length === 0 && <p className="muted" style={{ fontSize: 14 }}>No one owes you anything right now.</p>}
            {owed.slice(0, 8).map((o: any) => row(o, "#8C97FF", false))}
          </div>
        </div>
      </section>
      {(changes ?? []).length > 0 && (
        <section className="card">
          <div className="between"><h3 className="anton" style={{ margin: 0, fontSize: 22 }}>Plans that changed</h3><span className="mono muted">later mail that changes earlier mail</span></div>
          <div className="list" style={{ marginTop: 10 }}>
            {changes!.map((c: any, i: number) => (
              <Link key={i} to={`/inbox?thread=${encodeURIComponent(c.thread_id)}`} style={{ display: "block", padding: "10px 0", color: "#F4F4F6", textDecoration: "none" }}>
                <div className="between"><b style={{ fontSize: 14 }}>{c.subject}</b><span className="mono" style={{ fontSize: 10, color: "#FFD84D" }}>{c.kind} · {c.date.slice(5, 16)}</span></div>
                {c.earlier && <div style={{ fontSize: 13, color: "#8A8A94", marginTop: 3, textDecoration: "line-through" }}>{c.earlier}</div>}
                <div style={{ fontSize: 13, color: "#C9C9D1", marginTop: 2 }}>{c.now_says}</div>
              </Link>
            ))}
          </div>
        </section>
      )}
    </>
  );
}
