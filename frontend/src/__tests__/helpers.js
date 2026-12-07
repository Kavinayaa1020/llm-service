export const enc = new TextEncoder();

/** Build a fetch Response whose body streams the given SSE text pieces (each piece = one network chunk). */
export function sseResponse(pieces, { status = 200, delay = 0, signal } = {}) {
  const stream = new ReadableStream({
    async start(controller) {
      let aborted = false;
      signal?.addEventListener("abort", () => { aborted = true; try { controller.error(new DOMException("Aborted", "AbortError")); } catch { /* closed */ } });
      for (const p of pieces) {
        if (delay) await new Promise((r) => setTimeout(r, delay));
        if (aborted) return;
        controller.enqueue(enc.encode(p));
      }
      if (!aborted) controller.close();
    },
  });
  return new Response(stream, { status, headers: { "content-type": "text/event-stream" } });
}

export const ev = (name, data) => `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;

export const HEALTH = {
  status: "ok", fallback_order: ["gemini", "groq", "nvidia"],
  providers: {
    gemini: { configured: true, models: ["gemini-3.5-flash-lite"], cooldown_seconds: 0 },
    groq: { configured: true, models: ["openai/gpt-oss-20b"], cooldown_seconds: 0 },
    nvidia: { configured: false, models: [], cooldown_seconds: 0 },
  },
  cache: { enabled: true, entries: 0, max_entries: 100, hits: 0 },
};
