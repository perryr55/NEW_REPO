import { useMemo, useState } from "react";
import { api, useApi } from "../api";
import { Empty, ErrorBox, Loading, useToast } from "../components/ui";

const FLAP = { display: "inline-block", fontFamily: "'JetBrains Mono',monospace", textTransform: "uppercase" as const, letterSpacing: ".08em", background: "linear-gradient(#202028 0 49%,#060608 49% 52%,#1A1A21 52%)", borderRadius: 4, padding: "7px 9px", fontSize: 14 };
const SM = { background: "transparent", border: "1px solid #33333D", color: "#F4F4F6", borderRadius: 999, minHeight: 38, padding: "0 12px", font: "500 12px Inter,sans-serif", cursor: "pointer" };
const jack = (s: string) => (s === "on" ? ["#C8F169", "rgba(200,241,105,.12)", "#A1A1AA"] : s === "warn" ? ["#FF8A3C", "rgba(255,138,60,.12)", "#FF8A3C"] : ["#33333D", "transparent", "#8A8A94"]);

export default function Hermes() {
  const { data, error, loading, reload } = useApi<any>("/api/hermes");
  const go = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth" });
  return (
    <div className="page" style={{ gap: 22 }}>
      <div className="between" style={{ alignItems: "flex-end" }}>
        <div>
          <div className="mono muted">What Hermes does on its own, and what it’s plugged into</div>
          <h1 className="anton" style={{ margin: "8px 0 0", fontSize: 64 }}>Hermes</h1>
        </div>
        <nav aria-label="Hermes sections" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {[["routines", "[1] Routines"], ["connections", "[2] Connections"], ["runs", "[3] Runs"]].map(([id, l], i) => (
            <button key={id} type="button" onClick={() => go(id)} className="mono" style={{ cursor: "pointer", color: i === 0 ? "#0C0C10" : "#F4F4F6", background: i === 0 ? "#FFD84D" : "transparent", border: i === 0 ? 0 : "1px solid #33333D", padding: "10px 14px", borderRadius: 8 }}>{l}</button>
          ))}
        </nav>
      </div>
      {error && <ErrorBox error={error} retry={reload} />}
      {loading && !data && <Loading what="Checking on Hermes" />}
      {data && <>
        <Departures r={data.routines} reload={reload} />
        <Switchboard items={data.connections.items} stats={data.stats} />
        <Runs activity={data.activity} />
      </>}
    </div>
  );
}

function Departures({ r, reload }: { r: any; reload: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState("");
  const act = async (id: string, action: string) => {
    setBusy(id + action);
    try { const out = await api(`/api/hermes/routines/${encodeURIComponent(id)}/${action}`, { method: "POST" }); toast(out.ok ? `Done: ${action}.` : out.error ?? out.output ?? "Hermes refused."); reload(); }
    catch (e: any) { toast(e.message); } finally { setBusy(""); }
  };
  return (
    <section id="routines" style={{ background: "#060608", border: "1px solid #26262E", borderRadius: 20, padding: 22, overflowX: "auto" }}>
      <div className="between" style={{ minWidth: 820 }}>
        <h2 className="anton" style={{ margin: 0, fontSize: 30, color: "#FFD84D" }}>Departures</h2>
        <span className="mono" style={{ color: "#8A8A94" }}>Scripts use no model calls · they only fly while your Mac is awake</span>
      </div>
      {!r.ok || !r.jobs.length ? <div style={{ marginTop: 16 }}><Empty title="No routines yet">{r.note ?? "Ask Hermes on WhatsApp: “every weekday at 7:30, send me my briefing”."}</Empty></div> : (
        <div style={{ minWidth: 820, marginTop: 16, display: "grid", gridTemplateColumns: "130px 1.3fr 1.6fr 90px 170px 190px", gap: 10, alignItems: "center" }}>
          {["Time", "Routine", "Route", "Crew", "Status", ""].map((h) => <span key={h} className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>{h}</span>)}
          {r.jobs.map((j: any) => {
            const failed = /fail|error/i.test(String(j.last_status ?? ""));
            const status = j.state === "paused" ? "Paused" : failed ? "Failed" : j.last_run ? "On time" : "Scheduled";
            const sc = j.state === "paused" ? "#8A8A94" : failed ? "#FF8A3C" : "#C8F169";
            const route = `${(j.skills ?? []).join(", ") || (j.kind === "script" ? "script" : "agent")} → ${j.deliver || "local"}`;
            return [
              <span key={j.id + "t"} style={{ ...FLAP, color: "#FFD84D", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={String(j.schedule ?? "")}>{String(j.schedule ?? "—").slice(0, 12)}</span>,
              <span key={j.id + "n"} style={{ ...FLAP, color: "#F4F4F6" }}>{String(j.name).slice(0, 22)}</span>,
              <span key={j.id + "r"} style={{ fontSize: 13, color: "#C9C9D1" }}>{route}</span>,
              <span key={j.id + "k"} className="mono" style={{ fontSize: 10, color: j.kind === "agent" ? "#8C97FF" : "#C9C9D1" }}>{j.kind}</span>,
              <span key={j.id + "s"} style={{ ...FLAP, color: sc }} title={j.last_run ? `last ${j.last_run}` : ""}>{status}</span>,
              <span key={j.id + "b"} style={{ display: "flex", gap: 6, justifyContent: "flex-end" }}>
                <button type="button" style={SM} disabled={!!busy} onClick={() => act(j.id, "run")}>Run now</button>
                <button type="button" style={SM} disabled={!!busy} onClick={() => act(j.id, j.state === "paused" ? "resume" : "pause")}>{j.state === "paused" ? "Resume" : "Pause"}</button>
              </span>,
            ];
          })}
        </div>
      )}
    </section>
  );
}

function Switchboard({ items, stats }: { items: any[]; stats: any }) {
  return (
    <section id="connections" style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 22, padding: 24 }}>
      <div className="between"><h2 className="anton" style={{ margin: 0, fontSize: 26 }}>Switchboard</h2><span className="mono" style={{ color: "#8A8A94" }}>No keys or tokens are ever shown here</span></div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit,minmax(170px,1fr))", gap: 14, marginTop: 18 }}>
        {items.map((j) => {
          const [c, glow, dc] = jack(j.state);
          return (
            <div key={j.name} style={{ background: "#0F0F14", border: "1px solid #26262E", borderRadius: 18, padding: 16, display: "flex", gap: 14, alignItems: "center" }}>
              <span aria-hidden="true" style={{ flex: "0 0 auto", width: 44, height: 44, borderRadius: "50%", border: `4px solid ${c}`, display: "flex", alignItems: "center", justifyContent: "center", boxShadow: `0 0 0 4px ${glow}` }}><span style={{ width: 14, height: 14, borderRadius: "50%", background: "#000" }} /></span>
              <span style={{ minWidth: 0 }}><span style={{ display: "block", fontWeight: 600, fontSize: 14 }}>{j.name}</span><span style={{ display: "block", fontSize: 12, color: dc, marginTop: 2 }}>{j.detail}</span></span>
            </div>
          );
        })}
      </div>
      <div className="mono" style={{ fontSize: 10, color: "#8A8A94", marginTop: 16, display: "flex", flexWrap: "wrap", gap: 18 }}>
        <span>Database {stats.db_mb} MB</span><span>{stats.messages} emails indexed</span><span>{stats.to_embed} waiting to embed</span>
        {stats.last_sync && <span>Mail synced {stats.last_sync}</span>}<span>Watching {stats.watching}</span>
      </div>
    </section>
  );
}

/* A run: consecutive tool calls less than 10 minutes apart, shown as stops on a line. */
function Runs({ activity }: { activity: any[] }) {
  const runs = useMemo(() => {
    const asc = [...activity].filter((a) => a.ts).sort((a, b) => a.ts - b.ts);
    const out: any[][] = [];
    for (const a of asc) { const last = out[out.length - 1]; if (last && a.ts - last[last.length - 1].ts < 600) last.push(a); else out.push([a]); }
    return out.reverse();
  }, [activity]);
  const [ri, setRi] = useState(0);
  const [si, setSi] = useState(0);
  const run = runs[ri] ?? [];
  const stop = run[Math.min(si, run.length - 1)];
  const agentCalls = run.filter((a) => a.by === "agent").length;
  return (
    <section id="runs" style={{ background: "#16161C", border: "1px solid #26262E", borderRadius: 22, padding: 24 }}>
      {!run.length ? <><h2 className="anton" style={{ margin: 0, fontSize: 26 }}>Runs</h2><p className="muted">Nothing has run yet.</p></> : (<>
        <div className="between" style={{ alignItems: "flex-end" }}>
          <div>
            <div className="mono muted">Run {runs.length - ri} of {runs.length} · {run[0].time} · {run.some((a) => a.by === "script") ? "scheduled script" : run.some((a) => a.by === "you") ? "from the dashboard" : "Hermes"}</div>
            <h2 className="serif" style={{ margin: "6px 0 0", fontSize: 36, lineHeight: 1.05 }}>“{run[0].what}{run.length > 1 ? ` → ${run[run.length - 1].what}` : ""}”</h2>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <span className="mono" style={{ color: "#8A8A94" }}>{run.length} stops · {Math.max(1, run[run.length - 1].ts - run[0].ts)} s · {agentCalls} agent tool calls</span>
            <button type="button" style={SM} disabled={ri >= runs.length - 1} onClick={() => { setRi(ri + 1); setSi(0); }}>Earlier</button>
            <button type="button" style={SM} disabled={ri === 0} onClick={() => { setRi(ri - 1); setSi(0); }}>Later</button>
          </div>
        </div>
        <div style={{ position: "relative", marginTop: 30, overflowX: "auto" }}>
          <div style={{ minWidth: Math.max(820, run.length * 100), position: "relative", padding: "0 10px" }}>
            <div aria-hidden="true" style={{ position: "absolute", left: 30, right: 30, top: 21, height: 6, borderRadius: 3, background: "#8C97FF" }} />
            <div style={{ position: "relative", display: "flex", justifyContent: run.length > 1 ? "space-between" : "flex-start" }}>
              {run.slice(0, 12).map((a, i) => (
                <button key={i} type="button" onClick={() => setSi(i)} aria-pressed={si === i} style={{ background: "transparent", border: 0, cursor: "pointer", display: "flex", flexDirection: "column", alignItems: "center", gap: 8, width: 96, color: "#F4F4F6", padding: 0 }}>
                  <span style={{ width: 36, height: 36, borderRadius: "50%", background: si === i ? "#C8F169" : "#0C0C10", border: `6px solid ${si === i ? "#0C0C10" : "#8C97FF"}`, marginTop: 6 }} />
                  <span style={{ fontSize: 13, fontWeight: 600, textAlign: "center", lineHeight: 1.2 }}>{a.what.split(" (")[0]}</span>
                  <span className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>{i === 0 ? "0 s" : `+${a.ts - run[0].ts} s`}</span>
                </button>
              ))}
            </div>
          </div>
        </div>
        {stop && (
          <div style={{ marginTop: 20, background: "#0F0F14", border: "1px solid #26262E", borderRadius: 16, padding: "18px 20px", display: "flex", flexWrap: "wrap", gap: 20 }}>
            <div style={{ flex: "1 1 220px" }}><div className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>Stop {si + 1} · {stop.by} · {stop.tool}</div><div style={{ fontSize: 18, fontWeight: 600, marginTop: 6 }}>{stop.what}</div></div>
            <div style={{ flex: "1 1 240px" }}><div className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>When</div><div style={{ fontSize: 14, marginTop: 6, color: "#C9C9D1" }}>{stop.time}</div></div>
            <div style={{ flex: "1 1 240px" }}><div className="mono" style={{ fontSize: 10, color: "#8A8A94" }}>Came out</div><div style={{ fontSize: 14, marginTop: 6, color: "#C9C9D1" }}>{Object.entries(stop.details).map(([k, v]) => `${k}: ${v}`).join(" · ") || "—"}</div></div>
          </div>
        )}
        <p style={{ margin: "12px 0 0", fontSize: 12, color: "#8A8A94" }}>Built from the MCP audit log: counts and outcomes only. Queries, email text and the model’s private reasoning are not shown.</p>
      </>)}
    </section>
  );
}
