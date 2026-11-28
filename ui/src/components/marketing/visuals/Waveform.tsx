import { cn } from "@/lib/utils";

export type WaveState = "idle" | "listening" | "speaking";

// Deterministic bar heights (percent). A fixed formula, not Math.random(), so the
// server and client render the same markup and there is no hydration mismatch.
function barHeights(count: number): number[] {
  return Array.from({ length: count }, (_, i) => {
    const envelope = Math.sin((i / (count - 1)) * Math.PI); // quiet at both ends
    const texture = 0.55 + 0.45 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.6));
    return Math.max(14, Math.round(18 + 78 * envelope * texture));
  });
}

/**
 * Voice-activity bars. Decorative: the label next to it carries the state for
 * assistive tech. Motion is CSS-only and switched off by prefers-reduced-motion
 * (see .rs-wave in globals.css).
 */
export function Waveform({
  bars = 40,
  state = "idle",
  className,
}: {
  bars?: number;
  state?: WaveState;
  className?: string;
}) {
  const heights = barHeights(bars);
  return (
    <div className={cn("rs-wave h-full w-full", className)} data-state={state} aria-hidden>
      {heights.map((h, i) => (
        <span
          key={i}
          className="rs-wave-bar"
          style={{ "--h": `${h}%`, "--i": i } as React.CSSProperties}
        />
      ))}
    </div>
  );
}
