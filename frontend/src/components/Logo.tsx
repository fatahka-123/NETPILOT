/** NetPilot brand: the globe-and-network "N" mark with the NETPILOT wordmark (artwork in /public/brand). */
export function Logo({ dark = false, className = "", size = 34 }: { dark?: boolean; className?: string; size?: number }) {
  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/brand/netpilot-mark.png" alt="" width={size} height={size} className="shrink-0 rounded-full" style={{ width: size, height: size }} />
      <span className={`font-display text-[1.05rem] font-bold uppercase leading-none tracking-[0.16em] ${dark ? "text-navy-800 dark:text-white" : "text-white"}`}>NetPilot</span>
    </span>
  );
}
