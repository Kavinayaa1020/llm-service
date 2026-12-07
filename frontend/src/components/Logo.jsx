export default function Logo({ size = 24 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" className="logo">
      <rect width="32" height="32" rx="8" fill="var(--accent)" />
      <circle cx="9" cy="16" r="3" fill="#fff" />
      <circle cx="23" cy="9" r="3" fill="#fff" opacity=".6" />
      <circle cx="23" cy="23" r="3" fill="#fff" opacity=".6" />
      <path d="M12 16h4c3 0 4-3 4-6M12 16h4c3 0 4 3 4 6" stroke="#fff" strokeWidth="2" fill="none" strokeLinecap="round" />
    </svg>
  );
}
