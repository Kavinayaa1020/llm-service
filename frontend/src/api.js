// Backend URL comes from VITE_API_URL (see .env.example). Empty = same origin.
export const API_URL = (import.meta.env.VITE_API_URL || "").replace(/\/+$/, "");

/** Parse a Server-Sent-Events byte stream and call onEvent(name, data) for every event. */
export async function readSSE(body, onEvent) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.search(/\r?\n\r?\n/)) !== -1) {
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx).replace(/^\r?\n\r?\n/, "");
      let name = "message";
      const data = [];
      for (const line of raw.split(/\r?\n/)) {
        if (line.startsWith("event:")) name = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) {
        try {
          onEvent(name, JSON.parse(data.join("\n")));
        } catch {
          /* ignore malformed event */
        }
      }
    }
  }
}

/** POST /chat and stream the answer. Resolves when the stream ends. Throws on network/HTTP errors. */
export async function streamChat({ message, history, useCache = true, signal, onEvent }) {
  let res;
  try {
    res = await fetch(`${API_URL}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ message, history, use_cache: useCache, stream: true }),
      signal,
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    const e = new Error(
      `Can't reach the server${API_URL ? ` at ${API_URL}` : ""}. Check that the backend is running and that CORS allows this site.`
    );
    e.code = "network";
    throw e;
  }
  if (!res.ok) {
    let detail = `Server returned ${res.status}`;
    try {
      const j = await res.json();
      if (typeof j.detail === "string") detail = j.detail;
      else if (Array.isArray(j.detail)) detail = j.detail.map((d) => d.msg).join("; ");
    } catch {
      /* keep default */
    }
    const e = new Error(detail);
    e.code = "http";
    throw e;
  }
  await readSSE(res.body, onEvent);
}

export async function getHealth(signal) {
  const res = await fetch(`${API_URL}/health`, { signal });
  if (!res.ok) throw new Error(`Health check failed (${res.status})`);
  return res.json();
}

export async function testProvider(name) {
  const res = await fetch(`${API_URL}/diagnostics/${name}`, { method: "POST" });
  if (!res.ok) throw new Error(`Diagnostics failed (${res.status})`);
  return res.json();
}
