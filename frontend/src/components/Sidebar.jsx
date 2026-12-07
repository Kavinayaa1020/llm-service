import { useState } from "react";
import { Check, Moon, Pencil, SquarePen, Sun, Trash2, X, Activity } from "lucide-react";
import Logo from "./Logo.jsx";

function Item({ chat, active, onSelect, onRename, onRemove }) {
  const [editing, setEditing] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [draft, setDraft] = useState(chat.title);

  const commit = () => { onRename(chat.id, draft); setEditing(false); };

  if (editing)
    return (
      <li className="chat-item editing">
        <input
          autoFocus value={draft} aria-label="Conversation name" maxLength={60}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") commit(); if (e.key === "Escape") setEditing(false); }}
          onBlur={commit}
        />
      </li>
    );

  if (confirm)
    return (
      <li className="chat-item confirm">
        <span>Delete this chat?</span>
        <button className="icon-btn danger" aria-label="Confirm delete" onClick={() => onRemove(chat.id)}><Check size={15} /></button>
        <button className="icon-btn" aria-label="Cancel" onClick={() => setConfirm(false)}><X size={15} /></button>
      </li>
    );

  return (
    <li className={`chat-item${active ? " active" : ""}`}>
      <button className="chat-title" onClick={() => onSelect(chat.id)} title={chat.title}>{chat.title}</button>
      <span className="chat-actions">
        <button className="icon-btn" aria-label={`Rename ${chat.title}`} onClick={() => { setDraft(chat.title); setEditing(true); }}><Pencil size={14} /></button>
        <button className="icon-btn" aria-label={`Delete ${chat.title}`} onClick={() => setConfirm(true)}><Trash2 size={14} /></button>
      </span>
    </li>
  );
}

export default function Sidebar({ chats, activeId, onNew, onSelect, onRename, onRemove, theme, onTheme, onStatus, health, onClose }) {
  const sorted = [...chats].sort((a, b) => b.updatedAt - a.updatedAt);
  const dots = health ? Object.entries(health.providers) : [];
  return (
    <aside className="sidebar" aria-label="Conversations">
      <div className="side-head">
        <div className="brand"><Logo /><span>Relay</span></div>
        <button className="icon-btn mobile-only" aria-label="Close sidebar" onClick={onClose}><X size={18} /></button>
      </div>
      <button className="new-chat" onClick={onNew}><SquarePen size={16} />New chat</button>
      <nav className="chat-list">
        {sorted.length === 0 ? (
          <p className="empty-note">Your conversations will appear here.</p>
        ) : (
          <ul>
            {sorted.map((c) => (
              <Item key={c.id} chat={c} active={c.id === activeId} onSelect={onSelect} onRename={onRename} onRemove={onRemove} />
            ))}
          </ul>
        )}
      </nav>
      <div className="side-foot">
        <button className="status-btn" onClick={onStatus} aria-label="Provider status and settings">
          <Activity size={16} />
          <span>Providers</span>
          <span className="dots" aria-hidden="true">
            {dots.map(([n, p]) => <i key={n} className={`pdot ${n}${p.configured ? "" : " off"}`} title={`${n}: ${p.configured ? "key set" : "no key"}`} />)}
          </span>
        </button>
        <button className="icon-btn" onClick={onTheme} aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}>
          {theme === "dark" ? <Sun size={17} /> : <Moon size={17} />}
        </button>
      </div>
    </aside>
  );
}
