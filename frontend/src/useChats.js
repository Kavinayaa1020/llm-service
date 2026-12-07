import { useCallback, useEffect, useRef, useState } from "react";

const KEY = "relay.chats.v1";
const uid = () => Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || "null");
    if (raw && Array.isArray(raw.chats)) {
      // a reload mid-stream leaves a message flagged streaming; clear it
      raw.chats.forEach((c) => c.messages.forEach((m) => { if (m.streaming) { m.streaming = false; m.stopped = true; } }));
      return raw;
    }
  } catch { /* ignore */ }
  return { chats: [], activeId: null };
}

export function useChats() {
  const [state, setState] = useState(load);
  const timer = useRef(null);

  // debounce persistence so token streaming doesn't hammer localStorage
  useEffect(() => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { /* quota / private mode */ }
    }, 300);
    return () => clearTimeout(timer.current);
  }, [state]);

  const active = state.chats.find((c) => c.id === state.activeId) || null;

  const newChat = useCallback(() => setState((s) => ({ ...s, activeId: null })), []);
  const select = useCallback((id) => setState((s) => ({ ...s, activeId: id })), []);

  const createChat = useCallback((title) => {
    const chat = { id: uid(), title: title.slice(0, 60), messages: [], updatedAt: Date.now() };
    setState((s) => ({ chats: [chat, ...s.chats], activeId: chat.id }));
    return chat.id;
  }, []);

  const rename = useCallback((id, title) =>
    setState((s) => ({ ...s, chats: s.chats.map((c) => (c.id === id ? { ...c, title: title.trim() || c.title } : c)) })), []);

  const remove = useCallback((id) =>
    setState((s) => ({ chats: s.chats.filter((c) => c.id !== id), activeId: s.activeId === id ? null : s.activeId })), []);

  const updateMessages = useCallback((id, fn) =>
    setState((s) => ({ ...s, chats: s.chats.map((c) => (c.id === id ? { ...c, messages: fn(c.messages), updatedAt: Date.now() } : c)) })), []);

  return { state, active, newChat, select, createChat, rename, remove, updateMessages, uid };
}
