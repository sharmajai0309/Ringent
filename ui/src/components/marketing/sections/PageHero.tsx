import type { ReactNode } from "react";

import { Chip, Container } from "../primitives";
import { RingMotif } from "../visuals/RingMotif";

/** Hero for the supporting pages. Owns the page's single <h1>. */
export function PageHero({
  eyebrow,
  title,
  description,
  actions,
  aside,
}: {
  eyebrow: string;
  title: string;
  description: string;
  actions?: ReactNode;
  aside?: ReactNode;
}) {
  return (
    <section className="relative overflow-hidden bg-rs-bg">
      <RingMotif className="absolute -right-56 -top-52 hidden w-[720px] opacity-50 lg:block" />
      <Container
        className={
          aside
            ? "relative grid gap-12 pb-20 pt-14 sm:pt-20 lg:grid-cols-[1.05fr_1fr] lg:items-center lg:pb-24 lg:pt-24"
            : "relative pb-20 pt-14 sm:pt-20 lg:pb-24 lg:pt-24"
        }
      >
        <div className="max-w-2xl">
          <Chip tone="accent">{eyebrow}</Chip>
          <h1 className="mt-6 font-rs-display text-[clamp(2.4rem,5.2vw,3.9rem)] font-bold leading-[1.05] tracking-[-0.03em] text-rs-text text-balance">
            {title}
          </h1>
          <p className="mt-6 text-[18px] leading-relaxed text-rs-text-2 text-pretty">{description}</p>
          {actions ? <div className="mt-9 flex flex-col gap-3 sm:flex-row">{actions}</div> : null}
        </div>
        {aside ? <div className="min-w-0">{aside}</div> : null}
      </Container>
    </section>
  );
}
