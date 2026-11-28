import { ArrowDown } from "lucide-react";

import { cn } from "@/lib/utils";

import { MonoLabel } from "../primitives";

function Node({ children, tone = "plain" }: { children: React.ReactNode; tone?: "plain" | "hub" | "end" }) {
  return (
    <div
      className={cn(
        "rounded-lg border px-3 py-2 text-center text-[13px] font-medium",
        tone === "hub" && "border-rs-accent/50 bg-rs-accent/10 text-rs-text",
        tone === "plain" && "border-rs-border-strong bg-rs-elevated text-rs-text",
        tone === "end" && "border-rs-border bg-rs-bg text-rs-text-2",
      )}
    >
      {children}
    </div>
  );
}

function Arrow() {
  return (
    <div className="flex justify-center py-1.5 text-rs-muted" aria-hidden>
      <ArrowDown className="size-4" />
    </div>
  );
}

/**
 * The shape of a call flow built by Plan My Agent: greeting, a menu the caller
 * can return to, topics the caller can move between, then a wrap-up that is the
 * only way to the end of the call. Topic names are examples.
 */
export function TopicFlow({ topics, className }: { topics: string[]; className?: string }) {
  return (
    <div className={cn("w-full", className)} role="img" aria-label={`Call flow: greeting, menu, topics (${topics.join(", ")}), wrap-up, end`}>
      <Node>Greeting</Node>
      <Arrow />
      <Node tone="hub">Menu</Node>
      <div className="mt-1.5 rounded-xl border border-dashed border-rs-border-strong p-3" aria-hidden>
        <MonoLabel className="mb-2.5 block leading-snug">Topics: the caller can switch</MonoLabel>
        <ul className="grid grid-cols-2 gap-2">
          {topics.map((topic) => (
            <li key={topic}>
              <Node>{topic}</Node>
            </li>
          ))}
        </ul>
      </div>
      <Arrow />
      <Node>Wrap-up</Node>
      <Arrow />
      <Node tone="end">End of call</Node>
    </div>
  );
}
