"use client";

import { Check, Copy } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/** Copies `text` to the clipboard; announces the result politely. */
export function CopyButton({ text, label = "Copy code" }: { text: string; label?: string }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
  }, []);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      // Clipboard access can be refused (insecure origin, permissions policy).
      setState("failed");
    }
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 2000);
  }

  return (
    <>
      <button
        type="button"
        onClick={copy}
        className="inline-flex min-h-9 [@media(pointer:coarse)]:min-h-11 items-center gap-1.5 rounded-md border border-rs-border-strong bg-rs-elevated px-2.5 text-[12.5px] font-medium text-rs-text-2 transition-colors hover:text-rs-text"
      >
        {state === "copied" ? (
          <Check className="size-3.5 text-rs-accent" aria-hidden />
        ) : (
          <Copy className="size-3.5" aria-hidden />
        )}
        {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : label}
      </button>
      <span className="sr-only" role="status" aria-live="polite">
        {state === "copied" ? "Code copied to clipboard" : state === "failed" ? "Could not copy" : ""}
      </span>
    </>
  );
}
