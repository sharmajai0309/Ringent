import Link from "next/link";

import { BrandLogo } from "@/components/BrandLogo";

import { Container } from "./primitives";
import { FOOTER_COLUMNS } from "./site-config";

export function MarketingFooter() {
  return (
    <footer className="border-t border-rs-border bg-rs-bg-2">
      <Container className="py-16">
        <div className="grid gap-12 lg:grid-cols-[1.2fr_3fr]">
          <div className="max-w-xs">
            <BrandLogo inverse className="h-7" />
            <p className="mt-5 text-[14.5px] leading-relaxed text-rs-text-2">
              Voice agents that answer and make business calls in Hindi, Hinglish and English.
            </p>
          </div>
          <nav aria-label="Footer" className="grid grid-cols-2 gap-x-6 gap-y-10 sm:grid-cols-3 lg:grid-cols-6">
            {FOOTER_COLUMNS.map((column) => (
              <div key={column.title}>
                <h2 className="font-mono text-[12px] font-medium uppercase tracking-[0.12em] text-rs-muted">
                  {column.title}
                </h2>
                <ul className="mt-4 space-y-2.5">
                  {column.links.map((link) => (
                    <li key={link.label}>
                      {link.external ? (
                        <a
                          href={link.href}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="inline-flex items-center text-[14px] text-rs-text-2 transition-colors hover:text-rs-text [@media(pointer:coarse)]:min-h-11"
                        >
                          {link.label}
                          <span className="sr-only"> (opens in a new tab)</span>
                        </a>
                      ) : (
                        <Link
                          href={link.href}
                          className="inline-flex items-center text-[14px] text-rs-text-2 transition-colors hover:text-rs-text [@media(pointer:coarse)]:min-h-11"
                        >
                          {link.label}
                        </Link>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </nav>
        </div>
        <div className="mt-14 flex flex-col gap-2 border-t border-rs-border pt-6 text-[13px] text-rs-muted sm:flex-row sm:items-center sm:justify-between">
          <p>© {new Date().getFullYear()} Ringent</p>
          <p>Calls, names and numbers shown on this site are illustrative examples, not real customer data.</p>
        </div>
      </Container>
    </footer>
  );
}
