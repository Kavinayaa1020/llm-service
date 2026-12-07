import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import App from "../App.jsx";
import { HEALTH, ev, sseResponse } from "./helpers.js";

let calls;
function mockFetch(chatHandler) {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, init) => {
    if (String(url).endsWith("/health")) return new Response(JSON.stringify(HEALTH), { status: 200 });
    if (String(url).endsWith("/chat")) {
      const body = JSON.parse(init.body);
      calls.push(body);
      return chatHandler(body, calls.length, init.signal);
    }
    return new Response("{}", { status: 404 });
  }));
}
const okStream = (text = "Hello **world**", extra = {}) => sseResponse([
  ev("meta", { provider: "gemini", model: "gemini-3.5-flash-lite", cached: false, ttft_ms: 310, attempts: [{ provider: "gemini", ok: true, error: null }] }),
  ev("token", { text: text.slice(0, 6) }), ev("token", { text: text.slice(6) }),
  ev("done", { provider: "gemini", model: "gemini-3.5-flash-lite", cached: false, ttft_ms: 310, total_ms: 1200, attempts: [{ provider: "gemini", ok: true, error: null }], ...extra }),
]);

async function send(text) {
  const box = screen.getByLabelText("Message");
  fireEvent.change(box, { target: { value: text } });
  fireEvent.keyDown(box, { key: "Enter" });
}

beforeEach(() => { localStorage.clear(); });
afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("shows welcome with provider readiness from /health", async () => {
    mockFetch(() => okStream());
    render(<App />);
    expect(await screen.findByText(/Gemini ready/)).toBeTruthy();
    expect(screen.getByText(/NVIDIA needs a key/)).toBeTruthy();
  });

  it("streams a reply, renders markdown, shows provider + timing", async () => {
    mockFetch(() => okStream());
    render(<App />);
    await send("hi there");
    await waitFor(() => expect(screen.getByText("world").tagName).toBe("STRONG"));
    expect(screen.getByText("Gemini")).toBeTruthy();
    expect(screen.getByText(/first token 310 ms · total 1\.2 s/)).toBeTruthy();
    expect(calls[0]).toMatchObject({ message: "hi there", history: [], use_cache: true, stream: true });
    // sidebar entry created from first message
    expect(screen.getAllByText("hi there").length).toBeGreaterThan(0);
  });

  it("Shift+Enter does not send; empty input cannot send", async () => {
    mockFetch(() => okStream());
    render(<App />);
    const box = screen.getByLabelText("Message");
    fireEvent.change(box, { target: { value: "line1" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(calls.length).toBe(0);
    fireEvent.change(box, { target: { value: "   " } });
    expect(screen.getByLabelText("Send message").disabled).toBe(true);
  });

  it("sends conversation history on the second turn", async () => {
    mockFetch(() => okStream("Answer one"));
    render(<App />);
    await send("first");
    await screen.findByText(/Answer one/);
    await waitFor(() => expect(screen.getByLabelText("Send message")).toBeTruthy());
    await send("second");
    await waitFor(() => expect(calls.length).toBe(2));
    expect(calls[1].history).toEqual([{ role: "user", content: "first" }, { role: "assistant", content: "Answer one" }]);
  });

  it("marks cached responses distinctly", async () => {
    mockFetch(() => sseResponse([
      ev("meta", { provider: "groq", model: "openai/gpt-oss-20b", cached: true, ttft_ms: 2, attempts: [] }),
      ev("token", { text: "from cache" }),
      ev("done", { provider: "groq", model: "openai/gpt-oss-20b", cached: true, ttft_ms: 2, total_ms: 3, attempts: [] })]));
    render(<App />);
    await send("q");
    expect(await screen.findByText("Cached")).toBeTruthy();
    expect(screen.getByText("Groq")).toBeTruthy();
  });

  it("shows fallback status while waiting, then the route that failed", async () => {
    mockFetch(() => sseResponse([
      ev("fallback", { failed: "gemini", next: "groq", error: "rate_limit: HTTP 429" }),
      ev("meta", { provider: "groq", model: "m", cached: false, ttft_ms: 900, attempts: [
        { provider: "gemini", ok: false, error: "rate_limit: HTTP 429 quota" }, { provider: "groq", ok: true }] }),
      ev("token", { text: "recovered" }),
      ev("done", { provider: "groq", model: "m", cached: false, ttft_ms: 900, total_ms: 1500, attempts: [
        { provider: "gemini", ok: false, error: "rate_limit: HTTP 429 quota" }, { provider: "groq", ok: true }] })], { delay: 30 }));
    render(<App />);
    await send("q");
    expect(await screen.findByText(/Gemini is unavailable. Trying Groq/)).toBeTruthy();
    expect(await screen.findByText("rate limited")).toBeTruthy();
    expect(await screen.findByText("recovered")).toBeTruthy();
  });

  it("regenerate bypasses the cache and replaces the last answer", async () => {
    mockFetch((b, n) => okStream(n === 1 ? "First answer" : "Second answer"));
    render(<App />);
    await send("q");
    await screen.findByText(/First answer/);
    fireEvent.click(await screen.findByText("Regenerate"));
    await screen.findByText(/Second answer/);
    expect(calls[1]).toMatchObject({ message: "q", use_cache: false });
    expect(screen.queryByText(/First answer/)).toBeNull();
  });

  it("shows a provider error event with partial text kept", async () => {
    mockFetch(() => sseResponse([
      ev("meta", { provider: "gemini", model: "m", cached: false, ttft_ms: 5, attempts: [{ provider: "gemini", ok: true }] }),
      ev("token", { text: "partial " }),
      ev("error", { message: "gemini stopped mid-response: reset", code: "mid_stream", attempts: [] })]));
    render(<App />);
    await send("q");
    expect(await screen.findByText(/stopped mid-response/)).toBeTruthy();
    expect(screen.getByText(/partial/)).toBeTruthy();
  });

  it("shows a friendly message when the backend is unreachable", async () => {
    mockFetch(() => { throw new TypeError("Failed to fetch"); });
    render(<App />);
    await send("q");
    expect(await screen.findByText(/Can't reach the server/)).toBeTruthy();
  });

  it("shows server validation/HTTP errors", async () => {
    mockFetch(() => new Response(JSON.stringify({ detail: "message exceeds 8000 characters" }), { status: 413 }));
    render(<App />);
    await send("q");
    expect(await screen.findByText(/exceeds 8000/)).toBeTruthy();
  });

  it("renames and deletes conversations; new chat returns to welcome", async () => {
    mockFetch(() => okStream());
    render(<App />);
    await send("original title");
    await screen.findByText(/Hello/);
    fireEvent.click(screen.getByLabelText("Rename original title"));
    const input = screen.getByLabelText("Conversation name");
    fireEvent.change(input, { target: { value: "Renamed chat" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getAllByText("Renamed chat").length).toBeGreaterThan(0);
    fireEvent.click(screen.getAllByLabelText("New chat")[0]);
    expect(await screen.findByText(/Ask anything/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Delete Renamed chat"));
    fireEvent.click(screen.getByLabelText("Confirm delete"));
    expect(screen.queryByText("Renamed chat")).toBeNull();
  });

  it("toggles theme and collapses the sidebar", async () => {
    mockFetch(() => okStream());
    render(<App />);
    const before = document.documentElement.dataset.theme;
    fireEvent.click(screen.getByLabelText(/Switch to (dark|light) theme/));
    expect(document.documentElement.dataset.theme).not.toBe(before);
    fireEvent.click(screen.getByLabelText("Collapse sidebar"));
    expect(document.querySelector(".app").className).toContain("collapsed");
  });

  it("Stop aborts a running stream", async () => {
    mockFetch((_b, _n, signal) => sseResponse([ev("meta", { provider: "gemini", model: "m", cached: false, ttft_ms: 1, attempts: [] }), ev("token", { text: "slow" }), ev("token", { text: "er" })], { delay: 400, signal }));
    render(<App />);
    await send("q");
    fireEvent.click(await screen.findByLabelText("Stop generating"));
    expect(await screen.findByText("Stopped.")).toBeTruthy();
  });
});
