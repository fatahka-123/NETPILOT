export function Logo({ dark = false, className = "" }: { dark?: boolean; className?: string }) {
  return (
    <span className={`inline-flex items-center gap-2 ${className}`}>
      <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden="true">
        <defs><linearGradient id="npg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="rgb(var(--electric-400))" /><stop offset="1" stopColor="rgb(var(--electric-500))" /></linearGradient></defs>
        <rect width="32" height="32" rx="9" fill="url(#npg)" />
        <path d="M9 22V10l14 12V10" stroke="#fff" strokeWidth="2.6" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        <circle cx="23" cy="10" r="2.2" fill="#fff" />
      </svg>
      <span className={`font-display text-lg font-bold tracking-tight ${dark ? "text-navy-800 dark:text-white" : "text-white"}`}>Net<span className="text-electric-400">Pilot</span></span>
    </span>
  );
}
