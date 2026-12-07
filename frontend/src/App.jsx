import { useCallback, useEffect, useRef, useState } from "react";
import { PanelLeft, SquarePen } from "lucide-react";
import { getHealth, streamChat } from "./api.js";
import { useChats } from "./useChats.js";
import Sidebar from "./components/Sidebar.jsx";
import Composer from "./components/Composer.jsx";
import Message from "./components/Message.jsx";
import StatusPanel from "./components/StatusPanel.jsx";
import Logo from "./components/Logo.jsx";

const LABEL = { gemini: "Gemini", groq: "Groq", nvidia: "NVIDIA" };
const SUGGESTIONS = [
  "Explain how streaming responses work over HTTP",
  "Write a Python function that retries a request with backoff",
  "Summarise the pros and cons of SQLite for a small cache",
  "Draft a polite email asking for a deadline extension",
];

function Welcome({ health, onPick }) {
  const entries = health ? health.fallback_order.map((n) => [n, health.providers[n]]) : [];
  return (
    <div className="welcome">
      <Logo size={44} />
      <h1>Ask anything. Relay finds a provider that answers.</h1>
      <p className="lede">Requests go to Gemini first, then Groq, then NVIDIA. If one is down or out of quota, the next one picks it up.</p>
      {entries.length > 0 && (
        <p className="ready" aria-label="Provider readiness">
          {entries.map(([n, p]) => (
            <span key={n} className={p.configured ? "" : "off"}><i className={`pdot ${n}${p.configured ? "" : " off"}`} />{LABEL[n]} {p.configured ? "ready" : "needs a key"}</span>
          ))}
        </p>
      )}
      <div className="suggestions">
        {SUGGESTIONS.map((s) => (<button key={s} onClick={() => onPick(s)}>{s}</button>))}
      </div>
    </div>
  );
}

export default function App() {
  const chats = useChats();
  const { state, active, newChat, select, createChat, rename, remove, updateMessages, uid } = chats;
  const [busy, setBusy] = useState(false);
  const [waking, setWaking] = useState(false);
  const [health, setHealth] = useState(null);
  const [panel, setPanel] = useState(false);
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || "light");
  const [sidebar, setSidebar] = useState(() => {
    try { if (localStorage.getItem("relay.sidebar") === "closed") return false; } catch { /* ignore */ }
    return window.innerWidth > 860;
  });
  const abortRef = useRef(null);
  const scroller = useRef(null);
  const stick = useRef(true);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("relay.theme", theme); } catch { /* ignore */ }
  }, [theme]);

  useEffect(() => { try { localStorage.setItem("relay.sidebar", sidebar ? "open" : "closed"); } catch { /* ignore */ } }, [sidebar]);

  // health check on load; shows the "waking up" banner if a sleeping free-tier server is slow to answer
  useEffect(() => {
    const c = new AbortController();
    const t = setTimeout(() => setWaking(true), 3000);
    getHealth(c.signal).then(setHealth).catch(() => setHealth(null)).finally(() => { clearTimeout(t); setWaking(false); });
    return () => { c.abort(); clearTimeout(t); };
  }, []);

  const messages = active?.messages || [];
  const lastContent = messages[messages.length - 1]?.content;
  useEffect(() => {
    const el = scroller.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [messages.length, lastContent, active?.id]);

  const onScroll = () => {
    const el = scroller.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 140;
  };

  const run = useCallback(async (chatId, history, text, assistantId, useCache) => {
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setBusy(true);
    stick.current = true;
    let pending = "";
    let raf = 0;
    const patch = (p) => updateMessages(chatId, (ms) => ms.map((m) => (m.id === assistantId ? { ...m, ...(typeof p === "function" ? p(m) : p) } : m)));
    const flush = () => {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      if (!pending) return;
      const chunk = pending; pending = "";
      patch((m) => ({ content: m.content + chunk }));
    };
    const wake = setTimeout(() => setWaking(true), 4000);
    const clearWake = () => { clearTimeout(wake); setWaking(false); };

    try {
      await streamChat({
        message: text, history, useCache, signal: ctrl.signal,
        onEvent: (name, d) => {
          clearWake();
          if (name === "fallback") {
            patch({ status: `${LABEL[d.failed] || d.failed} is unavailable. Trying ${LABEL[d.next] || d.next}…` });
          } else if (name === "meta") {
            patch({ status: null, route: d.attempts, meta: { provider: d.provider, model: d.model, cached: d.cached, ttft_ms: d.ttft_ms } });
          } else if (name === "token") {
            pending += d.text;
            if (!raf) raf = requestAnimationFrame(flush);
          } else if (name === "done") {
            flush();
            patch((m) => ({ streaming: false, status: null, route: d.attempts?.length ? d.attempts : m.route,
              meta: { provider: d.provider, model: d.model, cached: d.cached, ttft_ms: d.ttft_ms, total_ms: d.total_ms } }));
          } else if (name === "error") {
            flush();
            patch({ streaming: false, status: null, error: d.message, route: d.attempts || [] });
          }
        },
      });
      flush();
      patch((m) => (m.streaming ? { streaming: false, status: null, error: m.content ? null : "The server closed the connection before sending an answer." } : {}));
    } catch (err) {
      flush();
      if (err.name === "AbortError") patch({ streaming: false, status: null, stopped: true });
      else patch({ streaming: false, status: null, error: err.message });
    } finally {
      clearWake();
      setBusy(false);
      abortRef.current = null;
    }
  }, [updateMessages]);

  const historyOf = (msgs) =>
    msgs.filter((m) => m.content && !m.error && !m.stopped).slice(-20).map((m) => ({ role: m.role, content: m.content }));

  const send = useCallback((text) => {
    if (busy) return;
    let chatId = active?.id;
    const prior = active ? active.messages : [];
    if (!chatId) chatId = createChat(text);
    const assistantId = uid();
    updateMessages(chatId, (ms) => [
      ...ms,
      { id: uid(), role: "user", content: text },
      { id: assistantId, role: "assistant", content: "", streaming: true },
    ]);
    run(chatId, historyOf(prior), text, assistantId, true);
  }, [busy, active, createChat, updateMessages, uid, run]);

  const regenerate = useCallback(() => {
    if (busy || !active) return;
    const ms = active.messages;
    const lastUser = [...ms].reverse().find((m) => m.role === "user");
    if (!lastUser) return;
    const idx = ms.indexOf(lastUser);
    const assistantId = uid();
    updateMessages(active.id, (cur) => [...cur.slice(0, idx + 1), { id: assistantId, role: "assistant", content: "", streaming: true }]);
    run(active.id, historyOf(ms.slice(0, idx)), lastUser.content, assistantId, false);
  }, [busy, active, updateMessages, uid, run]);

  const lastAssistantId = [...messages].reverse().find((m) => m.role === "assistant")?.id;
  const closeOnMobile = () => { if (window.innerWidth <= 860) setSidebar(false); };

  return (
    <div className={`app${sidebar ? "" : " collapsed"}`}>
      <Sidebar
        chats={state.chats} activeId={state.activeId}
        onNew={() => { newChat(); closeOnMobile(); }}
        onSelect={(id) => { select(id); closeOnMobile(); }}
        onRename={rename} onRemove={remove}
        theme={theme} onTheme={() => setTheme(theme === "dark" ? "light" : "dark")}
        onStatus={() => setPanel(true)} health={health} onClose={() => setSidebar(false)}
      />
      {sidebar && <div className="scrim" onClick={() => setSidebar(false)} />}
      <main className="main">
        <header className="topbar">
          <button className="icon-btn" onClick={() => setSidebar(!sidebar)} aria-label={sidebar ? "Collapse sidebar" : "Expand sidebar"}><PanelLeft size={18} /></button>
          <h2 className="topic">{active ? active.title : "New chat"}</h2>
          <button className="icon-btn" onClick={newChat} aria-label="New chat"><SquarePen size={18} /></button>
        </header>
        {waking && <div className="banner" role="status">Waking up the server, please wait. A free-tier server can take about a minute to start.</div>}
        <div className="scroll" ref={scroller} onScroll={onScroll}>
          <div className="thread">
            {messages.length === 0 ? (
              <Welcome health={health} onPick={send} />
            ) : (
              messages.map((m) => (
                <Message key={m.id} m={m} canRegenerate={m.id === lastAssistantId && !busy} onRegenerate={regenerate} />
              ))
            )}
          </div>
        </div>
        <Composer onSend={send} onStop={() => abortRef.current?.abort()} busy={busy} autoFocusKey={state.activeId} />
      </main>
      {panel && <StatusPanel onClose={() => setPanel(false)} />}
    </div>
  );
}
