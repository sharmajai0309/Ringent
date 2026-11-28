import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { CopyButton } from "./CopyButton";

export type CodeLanguage = "python" | "typescript" | "bash" | "toml";

const KEYWORDS: Record<CodeLanguage, string[]> = {
  python: ["from", "import", "with", "as", "for", "in", "def", "return", "None", "True", "False"],
  typescript: ["import", "from", "const", "await", "new", "async", "return", "true", "false"],
  bash: ["curl", "claude", "export"],
  toml: [],
};

const COMMENT: Record<CodeLanguage, string> = {
  python: "#.*",
  typescript: "//.*",
  bash: "#.*",
  toml: "#.*",
};

/**
 * Minimal syntax colouring: comments, strings and keywords only. Built from text
 * nodes and spans (no HTML injection) so it is safe for any snippet.
 */
export function highlight(code: string, language: CodeLanguage): ReactNode[] {
  const words = KEYWORDS[language].join("|");
  const pattern = new RegExp(
    `(${COMMENT[language]})|("(?:[^"\\\\]|\\\\.)*"|'(?:[^'\\\\]|\\\\.)*'|\`(?:[^\`\\\\]|\\\\.)*\`)${words ? `|\\b(${words})\\b` : ""}`,
    "g",
  );
  const nodes: ReactNode[] = [];
  let last = 0;
  let key = 0;
  for (const match of code.matchAll(pattern)) {
    const index = match.index ?? 0;
    if (index > last) nodes.push(code.slice(last, index));
    const [text, comment, string, keyword] = match;
    const tone = comment ? "text-rs-muted italic" : string ? "text-[#d9c2a0]" : keyword ? "text-rs-accent" : "";
    nodes.push(
      <span key={key++} className={tone}>
        {text}
      </span>,
    );
    last = index + text.length;
  }
  if (last < code.length) nodes.push(code.slice(last));
  return nodes;
}

export function CodeBlock({
  code,
  language,
  caption,
  className,
}: {
  code: string;
  language: CodeLanguage;
  caption?: string;
  className?: string;
}) {
  return (
    <div className={cn("overflow-hidden rounded-xl border border-rs-border-strong bg-rs-bg", className)}>
      <div className="flex items-center justify-between gap-3 border-b border-rs-border bg-rs-surface px-4 py-2">
        <span className="font-mono text-[12px] text-rs-muted">{caption ?? language}</span>
        <CopyButton text={code} />
      </div>
      <pre
        className="overflow-x-auto p-4 font-mono text-[13px] leading-[1.7] text-rs-text"
        // Long lines scroll sideways, so keyboard users must be able to focus it.
        tabIndex={0}
        role="region"
        aria-label={`${caption ?? language} (code, scrollable)`}
      >
        <code>{highlight(code, language)}</code>
      </pre>
    </div>
  );
}
