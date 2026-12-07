// Runs only when LIVE_API_URL is set, e.g. against a locally running backend:
//   LIVE_API_URL=http://localhost:8000 npm test
import { describe, expect, it } from "vitest";

const LIVE = process.env.LIVE_API_URL;

describe.skipIf(!LIVE)("live backend integration", () => {
  it("streams real SSE tokens through streamChat and reports provider metadata", async () => {
    const { streamChat } = await import("../api.js");
    const events = [];
    const stamps = [];
    await streamChat({ message: "integration check " + Date.now(), history: [], onEvent: (n, d) => { events.push([n, d]); stamps.push(Date.now()); } });
    const names = events.map((e) => e[0]);
    expect(names).toContain("meta");
    expect(names.filter((n) => n === "token").length).toBeGreaterThan(3);
    expect(names.at(-1)).toBe("done");
    // tokens must arrive incrementally, not in one burst
    expect(stamps.at(-1) - stamps[0]).toBeGreaterThan(50);
    const done = events.at(-1)[1];
    expect(done.provider).toBeTruthy();
    expect(done.cached).toBe(false);
  });

  it("second identical request is served from cache", async () => {
    const { streamChat } = await import("../api.js");
    const msg = "cache probe " + Date.now();
    const run = async () => { let done; await streamChat({ message: msg, history: [], onEvent: (n, d) => n === "done" && (done = d) }); return done; };
    expect((await run()).cached).toBe(false);
    expect((await run()).cached).toBe(true);
  });

  it("surfaces HTTP validation errors", async () => {
    const { streamChat } = await import("../api.js");
    await expect(streamChat({ message: "   ", history: [], onEvent() {} })).rejects.toThrow();
  });
});
