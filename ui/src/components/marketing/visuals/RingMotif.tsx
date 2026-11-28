import { cn } from "@/lib/utils";

/**
 * Concentric rings, with the two call-signal arcs from the logo mark picked out
 * in amber. Purely decorative: low contrast, behind content, never animated.
 */
export function RingMotif({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 640 640"
      fill="none"
      aria-hidden
      focusable="false"
      className={cn("pointer-events-none select-none", className)}
    >
      {[110, 170, 230, 290].map((r, i) => (
        <circle
          key={r}
          cx="320"
          cy="320"
          r={r}
          stroke="var(--rs-border-strong)"
          strokeOpacity={0.75 - i * 0.17}
          strokeWidth="1"
        />
      ))}
      <path
        d="M320 150 A170 170 0 0 1 470 232"
        stroke="var(--rs-accent)"
        strokeOpacity="0.55"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M320 90 A230 230 0 0 1 520 205"
        stroke="var(--rs-accent)"
        strokeOpacity="0.3"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </svg>
  );
}
