import { useEffect, useRef, useState } from "react";
import { ArrowUp, Square } from "lucide-react";

export default function Composer({ onSend, onStop, busy, autoFocusKey }) {
  const [text, setText] = useState("");
  const ref = useRef(null);

  useEffect(() => { ref.current?.focus(); }, [autoFocusKey]);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  }, [text]);

  const submit = () => {
    const t = text.trim();
    if (!t || busy) return;
    onSend(t);
    setText("");
  };

  return (
    <div className="composer-wrap">
      <div className="composer">
        <textarea
          ref={ref} rows={1} value={text} placeholder="Message Relay" aria-label="Message"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); }
          }}
        />
        {busy ? (
          <button className="send stop" onClick={onStop} aria-label="Stop generating"><Square size={14} fill="currentColor" /></button>
        ) : (
          <button className="send" onClick={submit} disabled={!text.trim()} aria-label="Send message"><ArrowUp size={18} /></button>
        )}
      </div>
      <p className="hint">Enter to send, Shift + Enter for a new line. Answers can be wrong; check anything important.</p>
    </div>
  );
}
