import { describe, expect, it } from "vitest";
import { readSSE } from "../api.js";
import { enc, ev } from "./helpers.js";

function bodyOf(pieces) {
  return new ReadableStream({ start(c) { pieces.forEach((p) => c.enqueue(enc.encode(p))); c.close(); } }) ;
}

describe("readSSE", () => {
  it("parses events split across arbitrary chunk boundaries", async () => {
    const full = ev("meta", { provider: "groq" }) + ev("token", { text: "Hel" }) + ev("token", { text: "lo ✓" }) + ev("done", { total_ms: 5 });
    const cut = [full.slice(0, 7), full.slice(7, 40), full.slice(40, 41), full.slice(41)];
    const got = [];
    await readSSE(bodyOf(cut), (n, d) => got.push([n, d]));
    expect(got.map((g) => g[0])).toEqual(["meta", "token", "token", "done"]);
    expect(got[2][1].text).toBe("lo ✓");
  });

  it("handles CRLF separators and ignores malformed data", async () => {
    const got = [];
    await readSSE(bodyOf(['event: token\r\ndata: {"text":"a"}\r\n\r\n', "event: token\ndata: {oops\n\n", 'event: token\ndata: {"text":"b"}\n\n']), (n, d) => got.push(d.text));
    expect(got).toEqual(["a", "b"]);
  });

  it("splits multi-byte characters that straddle chunks", async () => {
    const bytes = enc.encode(ev("token", { text: "नमस्ते" }));
    const body = new ReadableStream({ start(c) { c.enqueue(bytes.slice(0, 30)); c.enqueue(bytes.slice(30)); c.close(); } });
    const got = [];
    await readSSE(body, (n, d) => got.push(d.text));
    expect(got).toEqual(["नमस्ते"]);
  });
});
