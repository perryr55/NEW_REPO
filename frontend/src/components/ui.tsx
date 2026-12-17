import { ReactNode, createContext, useContext, useState, useCallback, useEffect } from "react";

export function Loading({ what = "Loading" }: { what?: string }) {
  return <p className="mono dim" role="status">{what}…</p>;
}

export function ErrorBox({ error, retry }: { error: string; retry?: () => void }) {
  return (
    <div className="err between" role="alert">
      <span>{error}</span>
      {retry && <button className="btn sm" onClick={retry}>Try again</button>}
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <div style={{ fontWeight: 600, fontSize: 16, color: "var(--text)" }}>{title}</div>
      {children && <div style={{ marginTop: 6, fontSize: 14, lineHeight: 1.55 }}>{children}</div>}
      {action && <div style={{ marginTop: 14 }}>{action}</div>}
    </div>
  );
}

export function Header({ kicker, title, right }: { kicker: string; title: ReactNode; right?: ReactNode }) {
  return (
    <div className="between" style={{ alignItems: "flex-end" }}>
      <div>
        <div className="mono muted">{kicker}</div>
        <h1 className="h1">{title}</h1>
      </div>
      {right}
    </div>
  );
}

export function Helmet({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 30 30" aria-hidden="true">
      <rect width="30" height="30" rx="8" fill="#C8F169" />
      <path d="M7 17 Q15 5 23 17 Z" fill="#0C0C10" />
      <circle cx="22" cy="8" r="4" fill="#FF8A3C" />
    </svg>
  );
}

const ToastCtx = createContext<(msg: string) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastHost({ children }: { children: ReactNode }) {
  const [msg, setMsg] = useState<string | null>(null);
  const show = useCallback((m: string) => setMsg(m), []);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 4200);
    return () => clearTimeout(t);
  }, [msg]);
  return (
    <ToastCtx.Provider value={show}>
      {children}
      {msg && <div className="toast" role="status">{msg}</div>}
    </ToastCtx.Provider>
  );
}

export const levelColor = (level: string) =>
  level === "high" ? "var(--orange)" : level === "medium" ? "var(--lime)" : "var(--line2)";

export function Bar({ value, color }: { value: number; color: string }) {
  return <div className="bar"><span style={{ width: `${Math.max(0, Math.min(100, value))}%`, background: color }} /></div>;
}
