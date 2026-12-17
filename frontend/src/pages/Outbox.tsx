import { useEffect, useState } from "react";
import { api, useApi } from "../api";
import { Empty, ErrorBox, Loading, useToast } from "../components/ui";

// Everything that would leave the computer. Approving sends the fingerprint of
// exactly what is shown; if the draft changed since, the server refuses.

type Check = { ok: boolean | null; label: string; detail: string };

function emailItem(d: any) {
  const fresh = (d.new_recipients || "").split(",").map((s: string) => s.trim()).filter(Boolean);
  const words = (d.body || "").split(/\s+/).filter(Boolean).length;
  const checks: Check[] = [
    fresh.length ? { ok: false, label: "New recipient", detail: `You have never written to ${fresh.join(", ")}. Check the address.` }
      : { ok: true, label: "Recipient", detail: "Someone you have written to before." },
    { ok: true, label: d.thread_id ? "Reply in thread" : "New email", detail: d.thread_id ? "Goes into the same conversation." : "Starts a new conversation." },
    { ok: words > 0 && words < 400, label: "Length", detail: `${words} words` },
    ...(d.blockers ?? []).map((b: string) => ({ ok: false, label: "Not resolved when drafted", detail: b })),
  ];
  return { key: `e${d.id}`, type: "email", id: d.id, kind: d.thread_id ? "Reply" : "Email", color: d.thread_id ? "#FF8A3C" : "#C8F169",
    title: d.subject, to: d.to_addrs + (d.cc_addrs ? `, cc ${d.cc_addrs}` : ""), subject: d.subject, body: d.body,
    when: `Drafted ${new Date(d.created_at * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}`,
    checks, state: (d.blockers ?? []).length ? "blocked" : fresh.length ? "check address" : "ready", hash: d.approval_hash, bind: "recipient, cc, subject and body", approve: "Approve & send", raw: d };
}

function postItem(p: any, li: any) {
  const warns: string[] = (p.checks?.warnings ?? []).map((w: any) => (typeof w === "string" ? w : w.problem));
  const checks: Check[] = [
    { ok: (p.checks?.chars ?? p.text.length) <= 3000, label: "Length", detail: `${(p.checks?.chars ?? p.text.length).toLocaleString()} of 3,000 characters` },
    ...warns.map((w) => ({ ok: false, label: "Check this", detail: w })),
    { ok: !!li?.can_post, label: "LinkedIn", detail: li?.can_post ? `Connected · ${li.days_left} days left on the sign-in` : (li?.next ?? "Not connected") },
  ];
  return { key: `p${p.id}`, type: "post", id: p.id, kind: "LinkedIn", color: "#F3B4FF", title: p.status === "scheduled" ? `Post · ${p.scheduled_at_local}` : `Post #${p.id}`,
    to: "Your LinkedIn profile · public", subject: p.text.split("\n")[0].slice(0, 90), body: p.text,
    when: p.status === "scheduled" ? "Scheduled, approved" : "Draft", checks, state: warns.length ? "check" : p.status === "scheduled" ? "scheduled" : "ready",
    hash: p.approval_hash, bind: "profile and text", approve: "Approve & post", raw: p };
}

export default function Outbox() {
  const { data, error, loading, reload } = useApi<any>("/api/outbox");
  const [sel, setSel] = useState(0);
  const items = data ? [...data.emails.map(emailItem), ...data.posts.map((p: any) => postItem(p, data.linkedin))] : [];
  useEffect(() => { if (sel >= items.length) setSel(0); }, [items.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const cur = items[sel];
  return (
    <div className="page" style={{ gap: 18 }}>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">Everything that would leave your computer</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Waiting for you</h1>
        </div>
        <span className="mono muted">Approval is tied to exactly what you see · edits ask again</span>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {loading && !data && <Loading what="Opening the outbox" />}
      {data && items.length === 0 && <Empty title="Nothing is waiting">When you or Hermes draft an email or a LinkedIn post, it waits here until you approve it.</Empty>}
      {cur && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "flex-start" }}>
          <div style={{ flex: "1 1 300px", minWidth: 0, display: "flex", flexDirection: "column", gap: 10 }}>
            {items.map((it, i) => (
              <button key={it.key} type="button" onClick={() => setSel(i)} style={{ textAlign: "left", cursor: "pointer", background: i === sel ? "#1C1C24" : "#16161C", border: `1px solid ${i === sel ? "#C8F169" : "#26262E"}`, borderRadius: 18, padding: "16px 18px", color: "#F4F4F6", font: "inherit" }}>
                <span className="between" style={{ gap: 8 }}><span className="mono" style={{ fontSize: 10, padding: "4px 9px", borderRadius: 999, color: "#0C0C10", background: it.color }}>{it.kind}</span><span className="mono" style={{ fontSize: 10, color: it.state === "ready" ? "#C8F169" : it.state === "scheduled" ? "#F3B4FF" : "#FF8A3C" }}>{it.state}</span></span>
                <span style={{ display: "block", fontWeight: 600, fontSize: 15, marginTop: 10 }}>{it.title}</span>
                <span style={{ display: "block", fontSize: 13, color: "#A1A1AA", marginTop: 3 }}>{it.to}</span>
              </button>
            ))}
          </div>
          <Detail key={cur.key} it={cur} reload={reload} />
        </div>
      )}
      {data?.recent?.length > 0 && (
        <section className="card">
          <h2 className="anton" style={{ margin: 0, fontSize: 20 }}>Recently decided</h2>
          <div className="list" style={{ marginTop: 8 }}>
            {data.recent.map((r: any) => (
              <div key={r.id} className="between" style={{ padding: "9px 0", fontSize: 14 }}>
                <span>{r.subject}<span className="muted" style={{ display: "block", fontSize: 12 }}>to {r.to_addrs}{r.decided_via ? ` · via ${r.decided_via}` : ""}</span></span>
                <span className="mono" style={{ fontSize: 10, color: r.status === "sent" ? "#C8F169" : r.status === "failed" ? "#FF8A3C" : "#A1A1AA" }}>{r.status}</span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}

function Detail({ it, reload }: { it: any; reload: () => void }) {
  const toast = useToast();
  const [confirm, setConfirm] = useState(false);
  const [edit, setEdit] = useState(false);
  const [text, setText] = useState(it.body);
  const [when, setWhen] = useState("");
  const [busy, setBusy] = useState(false);
  const base = it.type === "email" ? `/api/outbox/email/${it.id}` : `/api/outbox/post/${it.id}`;
  const run = async (fn: () => Promise<any>, ok: (r: any) => string) => {
    setBusy(true);
    try { const r = await fn(); toast(r.ok === false ? r.error ?? "Failed." : ok(r)); } catch (e: any) { toast(e.message); }
    finally { setBusy(false); setConfirm(false); reload(); }
  };
  const approve = () => run(() => api(`${base}/approve`, { body: { approval_hash: it.hash, at: when } }), (r) => (it.type === "email" ? "Sent." : `LinkedIn: ${r.status}.`));
  const reject = () => run(() => api(`${base}/reject`, { body: {} }), () => "Rejected. Nothing was sent.");
  const saveEdit = () => run(async () => {
    const d = it.raw;
    const r = await api("/api/drafts", { body: { body: text, to: d.thread_id ? "" : d.to_addrs, cc: d.thread_id ? "" : d.cc_addrs, subject: d.thread_id ? "" : d.subject, reply_to_message_id: d.reply_to_message_id || null } });
    if (r.ok) await api(`${base}/reject`, { body: {} });
    return r;
  }, () => "Saved as a new draft. Approve it again.");
  const blocked = it.checks.some((c: Check) => c.ok === false) && !confirm;
  return (
    <section className="card" style={{ flex: "2.2 1 560px", minWidth: 0 }}>
      <div className="between" style={{ alignItems: "flex-start" }}>
        <div><div className="mono muted">{it.kind} · to {it.to}</div><h2 style={{ margin: "8px 0 0", fontSize: 22 }}>{it.subject}</h2></div>
        <span className="mono" style={{ color: "#8A8A94" }}>{it.when}</span>
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 16, marginTop: 18 }}>
        {edit ? (
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={14} aria-label="Edit the email" style={{ flex: "3 1 340px", minWidth: 0, background: "#E8E8E3", color: "#0C0C10", borderRadius: 10, padding: "20px 22px", font: "15px/1.6 Inter,sans-serif", border: "2px solid #C8F169" }} />
        ) : (
          <div style={{ flex: "3 1 340px", minWidth: 0, background: it.type === "post" ? "#FFFFFF" : "#E8E8E3", color: "#0C0C10", borderRadius: 10, padding: "20px 22px", fontSize: 15, lineHeight: 1.6, whiteSpace: "pre-wrap" }}>{it.body}</div>
        )}
        <div style={{ flex: "2 1 240px", minWidth: 0 }}>
          <div className="mono" style={{ color: "#8A8A94" }}>Ready to send?</div>
          <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 10 }}>
            {it.checks.map((c: Check, i: number) => (
              <div key={i} style={{ background: "#0F0F14", border: `1px solid ${c.ok === false ? "#FF8A3C" : "#26262E"}`, borderRadius: 14, padding: "12px 14px" }}>
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}><span style={{ width: 20, height: 20, borderRadius: "50%", background: c.ok === false ? "#FF8A3C" : "#C8F169", color: "#0C0C10", fontSize: 12, fontWeight: 700, display: "flex", alignItems: "center", justifyContent: "center" }}>{c.ok === false ? "!" : "✓"}</span><span style={{ fontWeight: 600, fontSize: 14 }}>{c.label}</span></div>
                <div className="muted" style={{ fontSize: 13, marginTop: 6 }}>{c.detail}</div>
              </div>
            ))}
            {it.type === "post" && (
              <label style={{ fontSize: 13 }}><span className="mono muted">Post at (blank = now, IST)</span>
                <input className="input" style={{ marginTop: 6, padding: "10px 12px" }} placeholder="2026-12-21 09:30" value={when} onChange={(e) => setWhen(e.target.value)} /></label>
            )}
          </div>
        </div>
      </div>
      <div style={{ marginTop: 18, display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center", justifyContent: "space-between", borderTop: "1px solid #26262E", paddingTop: 16 }}>
        <span className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>Bound to {it.bind} · fingerprint {it.hash}</span>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          {it.type === "email" && (edit
            ? <><button className="btn" disabled={busy} onClick={() => { setEdit(false); setText(it.body); }}>Cancel</button><button className="btn go" disabled={busy || !text.trim()} onClick={saveEdit}>Save changes</button></>
            : <button className="btn" disabled={busy} onClick={() => setEdit(true)}>Edit</button>)}
          {!edit && <button className="btn" disabled={busy} onClick={reject}>Reject</button>}
          {!edit && (blocked
            ? <button className="btn" style={{ background: "#26262E", border: 0 }} onClick={() => setConfirm(true)}>I checked the items above</button>
            : confirm && it.checks.every((c: Check) => c.ok !== false)
              ? <button className="btn go" disabled={busy} onClick={approve}>{busy ? "Working…" : it.type === "email" ? `Yes, send to ${it.raw.to_addrs}` : when ? `Yes, schedule for ${when}` : "Yes, post publicly now"}</button>
              : confirm ? <button className="btn go" disabled={busy} onClick={approve}>{busy ? "Working…" : "Yes, approve anyway"}</button>
              : <button className="btn go" disabled={busy} onClick={() => setConfirm(true)}>{it.type === "post" && when ? "Approve schedule" : it.approve}</button>)}
        </div>
      </div>
    </section>
  );
}
