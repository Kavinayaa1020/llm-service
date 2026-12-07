import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import { Check, Copy, Layers, RefreshCw, TriangleAlert } from "lucide-react";
import Logo from "./Logo.jsx";

const LABEL = { gemini: "Gemini", groq: "Groq", nvidia: "NVIDIA" };
const REASON = {
  auth: "key rejected", rate_limit: "rate limited", model: "model unavailable", timeout: "timed out",
  network: "unreachable", server: "provider error", empty: "no output", bad_request: "bad request",
};
const label = (p) => LABEL[p] || p;
const reason = (err) => REASON[(err || "").split(":")[0]] || "failed";
const secs = (ms) => (ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${ms} ms`);

function nodeText(n) {
  if (n == null || typeof n === "boolean") return "";
  if (typeof n === "string" || typeof n === "number") return String(n);
  if (Array.isArray(n)) return n.map(nodeText).join("");
  return nodeText(n.props?.children);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } finally { ta.remove(); }
  }
}

function CopyBtn({ getText, label: text = "Copy", className = "" }) {
  const [done, setDone] = useState(false);
  return (
    <button
      className={`copy-btn ${className}`}
      onClick={async () => { await copyText(getText()); setDone(true); setTimeout(() => setDone(false), 1500); }}
      aria-label={done ? "Copied" : text}
    >
      {done ? <Check size={14} /> : <Copy size={14} />}<span>{done ? "Copied" : text}</span>
    </button>
  );
}

function Pre({ children }) {
  const code = Array.isArray(children) ? children[0] : children;
  const lang = /language-([\w-]+)/.exec(code?.props?.className || "")?.[1] || "text";
  return (
    <div className="codeblock">
      <div className="codebar"><span>{lang}</span><CopyBtn getText={() => nodeText(code?.props?.children).replace(/\n$/, "")} /></div>
      <pre>{children}</pre>
    </div>
  );
}

function Trail({ m }) {
  const meta = m.meta;
  if (!meta) return null;
  const failed = (m.route || []).filter((a) => !a.ok);
  return (
    <div className="trail" aria-label="Provider route">
      {failed.map((a, i) => (
        <span className="hop fail" key={i} title={a.error}>
          <i className={`pdot ${a.provider}`} />{label(a.provider)}<em>{reason(a.error)}</em>
        </span>
      ))}
      {failed.length > 0 && <span className="arrow" aria-hidden="true">›</span>}
      <span className="hop ok" title={meta.model}>
        <i className={`pdot ${meta.provider}`} />{label(meta.provider)}
        <em className="model">{meta.model}</em>
      </span>
      {meta.cached ? (
        <span className="badge cached" title="Served from the response cache; no provider was called"><Layers size={12} />Cached</span>
      ) : null}
      {meta.ttft_ms != null && (
        <span className="timing">{meta.cached ? "" : "first token "}{secs(meta.ttft_ms)}{meta.total_ms != null && !meta.cached ? ` · total ${secs(meta.total_ms)}` : ""}</span>
      )}
    </div>
  );
}

export default function Message({ m, canRegenerate, onRegenerate }) {
  if (m.role === "user") return (<div className="msg user"><div className="bubble">{m.content}</div></div>);

  const waiting = m.streaming && !m.content;
  return (
    <div className="msg assistant" data-streaming={m.streaming ? "true" : "false"}>
      <div className="avatar"><Logo size={26} /></div>
      <div className="body">
        {waiting && (
          <div className="thinking" role="status">
            <span className="dotspin"><i /><i /><i /></span>
            <span>{m.status || "Connecting to a provider…"}</span>
          </div>
        )}
        {m.content && (
          <div className={`md${m.streaming ? " live" : ""}`}>
            <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[[rehypeHighlight, { detect: true, ignoreMissing: true }]]} components={{ pre: Pre }}>
              {m.content}
            </ReactMarkdown>
          </div>
        )}
        {m.streaming && m.content && m.status && <div className="inline-status">{m.status}</div>}
        {m.stopped && <p className="note">Stopped.</p>}
        {m.error && (
          <div className="error-box" role="alert"><TriangleAlert size={16} /><div><strong>Couldn’t finish this answer</strong><p>{m.error}</p></div></div>
        )}
        {!m.streaming && (
          <div className="foot">
            {m.content && <CopyBtn getText={() => m.content} label="Copy" />}
            {canRegenerate && (
              <button className="copy-btn" onClick={onRegenerate}><RefreshCw size={14} /><span>Regenerate</span></button>
            )}
          </div>
        )}
        <Trail m={m} />
      </div>
    </div>
  );
}
