import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export type StatusTone = "success" | "info" | "warning" | "danger" | "neutral";

// One meaning per colour: green = working or done, blue = in progress, amber = needs a look,
// red = failed, grey = switched off or not started. Text colours are dark enough on their tint
// for AA contrast, and the dot plus the label mean colour is never the only signal.
const TONES: Record<StatusTone, string> = {
  success: "bg-green-100 text-green-800 dark:bg-green-950/60 dark:text-green-300",
  info: "bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300",
  warning: "bg-amber-100 text-amber-900 dark:bg-amber-950/60 dark:text-amber-300",
  danger: "bg-red-100 text-red-800 dark:bg-red-950/60 dark:text-red-300",
  neutral: "bg-muted text-muted-foreground",
};

export function StatusChip({
  tone,
  pulse = false,
  className,
  children,
}: {
  tone: StatusTone;
  /** Gentle pulse for something still working; stops for reduced motion. */
  pulse?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold",
        TONES[tone],
        className,
      )}
    >
      <span
        className={cn("h-1.5 w-1.5 rounded-full bg-current", pulse && "animate-pulse motion-reduce:animate-none")}
        aria-hidden
      />
      {children}
    </span>
  );
}

/** Campaign state to tone, shared by the list and the detail page. */
export function campaignStateTone(state: string): StatusTone {
  switch (state) {
    case "running":
      return "info";
    case "paused":
      return "warning";
    case "completed":
      return "success";
    case "failed":
      return "danger";
    default:
      return "neutral";
  }
}
