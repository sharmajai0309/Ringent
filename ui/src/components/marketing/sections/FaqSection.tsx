import { ChevronDown } from "lucide-react";

import { type Faq,FAQS } from "../faq";
import { Container, Section, SectionHeader } from "../primitives";

/**
 * FAQ built on native <details>/<summary>: keyboard and screen-reader support
 * come from the browser, no script needed, and the answers stay in the HTML.
 */
export function FaqSection({ items = FAQS, id }: { items?: Faq[]; id?: string }) {
  return (
    <Section id={id} tone="alt">
      <Container className="grid gap-12 lg:grid-cols-[1fr_1.6fr] [&>*]:min-w-0">
        <SectionHeader eyebrow="FAQ" title="Questions people ask before they start." />
        <div className="divide-y divide-rs-border border-y border-rs-border">
          {items.map((faq) => (
            <details key={faq.id} className="group py-1">
              <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-6 py-3 text-left text-[16.5px] font-medium text-rs-text [&::-webkit-details-marker]:hidden">
                {faq.question}
                <ChevronDown
                  className="size-5 shrink-0 text-rs-muted transition-transform duration-150 group-open:rotate-180"
                  aria-hidden
                />
              </summary>
              <p className="max-w-2xl pb-5 pr-10 text-[15.5px] leading-relaxed text-rs-text-2">{faq.answer}</p>
            </details>
          ))}
        </div>
      </Container>
    </Section>
  );
}
