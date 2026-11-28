import { ArrowRight, ArrowUpRight } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export function Container({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("mx-auto w-full max-w-[1200px] px-5 sm:px-8", className)}>{children}</div>;
}

export function Section({
  id,
  className,
  tone = "base",
  bordered = true,
  children,
}: {
  id?: string;
  className?: string;
  tone?: "base" | "alt";
  bordered?: boolean;
  children: ReactNode;
}) {
  return (
    <section
      id={id}
      className={cn(
        "scroll-mt-20 py-20 sm:py-28",
        tone === "alt" ? "bg-rs-bg-2" : "bg-rs-bg",
        bordered && "border-t border-rs-border",
        className,
      )}
    >
      {children}
    </section>
  );
}

export function Eyebrow({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn("font-mono text-[12px] font-medium uppercase tracking-[0.12em] text-rs-accent", className)}>
      {children}
    </p>
  );
}

/** Section heading block. Renders an <h2>; the hero owns the page's only <h1>. */
export function SectionHeader({
  eyebrow,
  title,
  description,
  className,
  align = "left",
}: {
  eyebrow?: string;
  title: ReactNode;
  description?: ReactNode;
  className?: string;
  align?: "left" | "center";
}) {
  return (
    <div className={cn("max-w-3xl", align === "center" && "mx-auto text-center", className)}>
      {eyebrow ? <Eyebrow className="mb-4">{eyebrow}</Eyebrow> : null}
      <h2 className="font-rs-display text-[clamp(1.9rem,4vw,3rem)] font-semibold leading-[1.1] tracking-[-0.02em] text-rs-text text-balance">
        {title}
      </h2>
      {description ? (
        <p className="mt-5 text-[17px] leading-relaxed text-rs-text-2 text-pretty">{description}</p>
      ) : null}
    </div>
  );
}

type ButtonVariant = "primary" | "secondary" | "ghost";

const BUTTON_BASE =
  "inline-flex min-h-11 items-center justify-center gap-2 whitespace-nowrap rounded-lg px-5 text-[15px] font-medium transition-colors duration-150";

const BUTTON_VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-rs-accent text-rs-accent-fg hover:bg-rs-accent-hover",
  secondary: "border border-rs-border-strong bg-rs-surface text-rs-text hover:bg-rs-elevated hover:border-rs-muted/60",
  ghost: "text-rs-text-2 hover:text-rs-text",
};

export function ButtonLink({
  href,
  variant = "primary",
  external,
  className,
  children,
}: {
  href: string;
  variant?: ButtonVariant;
  external?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const classes = cn(BUTTON_BASE, BUTTON_VARIANTS[variant], className);
  if (external) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer" className={classes}>
        {children}
        <ArrowUpRight className="size-4" aria-hidden />
        <span className="sr-only">(opens in a new tab)</span>
      </a>
    );
  }
  return (
    <Link href={href} className={classes}>
      {children}
    </Link>
  );
}

export function TextLink({
  href,
  external,
  className,
  children,
}: {
  href: string;
  external?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const classes = cn(
    "group inline-flex items-center gap-1.5 text-[15px] font-medium text-rs-text transition-colors hover:text-rs-accent",
    className,
  );
  const icon = external ? (
    <ArrowUpRight className="size-4 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden />
  ) : (
    <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
  );
  if (external) {
    return (
      <a href={href} target="_blank" rel="noopener noreferrer" className={classes}>
        {children}
        {icon}
        <span className="sr-only">(opens in a new tab)</span>
      </a>
    );
  }
  return (
    <Link href={href} className={classes}>
      {children}
      {icon}
    </Link>
  );
}

/** Raised panel used for grouped content. Plain surface and hairline, no shadow. */
export function Panel({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <div className={cn("rounded-xl border border-rs-border bg-rs-surface", className)}>{children}</div>
  );
}

/** Small monospace label for technical metadata (direction, status, timers). */
export function MonoLabel({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <span className={cn("font-mono text-[12px] uppercase tracking-[0.1em] text-rs-muted", className)}>
      {children}
    </span>
  );
}

export function Chip({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: "neutral" | "accent";
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[12px] font-medium leading-none",
        tone === "accent"
          ? "border-rs-accent/40 bg-rs-accent/10 text-rs-accent"
          : "border-rs-border-strong bg-rs-elevated text-rs-text-2",
        className,
      )}
    >
      {children}
    </span>
  );
}
