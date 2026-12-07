import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { API_URL, getHealth, testProvider } from "../api.js";

const LABEL = { gemini: "Gemini", groq: "Groq", nvidia: "NVIDIA" };

export default function StatusPanel({ onClose }) {
  const [health, setHealth] = useState(null);
  const [err, setErr] = useState(null);
  const [tests, setTests] = useState({});

  useEffect(() => {
    const c = new AbortController();
    getHealth(c.signal).then(setHealth).catch((e) => e.name !== "AbortError" && setErr("Backend unreachable. Is it running?"));
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => { c.abort(); window.removeEventListener("keydown", onKey); };
  }, [onClose]);

  const runTest = async (name) => {
    setTests((t) => ({ ...t, [name]: { loading: true } }));
    try {
      const res = await testProvider(name);
      setTests((t) => ({ ...t, [name]: { res } }));
    } catch (e) {
      setTests((t) => ({ ...t, [name]: { error: e.message } }));
    }
  };

  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="panel" role="dialog" aria-modal="true" aria-label="Provider status">
        <div className="panel-head">
          <h2>Providers</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><X size={18} /></button>
        </div>
        {err && <p className="error-inline">{err}</p>}
        {!health && !err && <p className="muted">Checking backend…</p>}
        {health && (
          <>
            <p className="muted">Requests try providers in this order and move on if one fails before answering: {health.fallback_order.map((n) => LABEL[n] || n).join(" → ")}.</p>
            <ul className="prov-list">
              {health.fallback_order.map((n) => {
                const p = health.providers[n];
                const t = tests[n];
                return (
                  <li key={n}>
                    <div className="prov-row">
                      <i className={`pdot ${n}${p.configured ? "" : " off"}`} />
                      <strong>{LABEL[n] || n}</strong>
                      <span className={`pill ${p.configured ? "ok" : "off"}`}>{p.configured ? "key set" : "no key"}</span>
                      {p.cooldown_seconds > 0 && <span className="pill warn">paused {p.cooldown_seconds}s</span>}
                      <button className="btn-sm" disabled={!p.configured || t?.loading} onClick={() => runTest(n)}>{t?.loading ? "Testing…" : "Test"}</button>
                    </div>
                    {p.configured && <p className="models">{p.models.join(", ")}</p>}
                    {t?.error && <p className="error-inline">{t.error}</p>}
                    {t?.res?.results?.map((r) => (
                      <p key={r.model} className={r.ok ? "test-ok" : "error-inline"}>
                        {r.ok ? `${r.model}: replied in ${r.total_ms} ms (first token ${r.ttft_ms} ms)` : `${r.model}: ${r.error}`}
                      </p>
                    ))}
                  </li>
                );
              })}
            </ul>
            <p className="muted small">
              Cache: {health.cache.enabled ? `${health.cache.entries}/${health.cache.max_entries} entries, ${health.cache.hits} hits` : "off"} · Backend: {API_URL || "same origin"}
            </p>
            {health.status !== "ok" && <p className="error-inline">{health.detail}</p>}
          </>
        )}
      </div>
    </div>
  );
}
