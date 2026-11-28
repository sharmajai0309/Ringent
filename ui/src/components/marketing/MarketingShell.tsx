import type { ReactNode } from "react";

import type { MarketingAuth } from "@/lib/marketing/auth-links";
import { cn } from "@/lib/utils";

import { inter, manrope } from "./fonts";
import { MarketingFooter } from "./MarketingFooter";
import { MarketingHeader } from "./MarketingHeader";

/**
 * Page frame for every public marketing page: skip link, header, footer and the
 * `.rs-site` dark scope (tokens in globals.css). Pages pass in the account links
 * resolved by getMarketingAuth().
 */
export function MarketingShell({ auth, children }: { auth: MarketingAuth; children: ReactNode }) {
  return (
    <div className={cn("dark rs-site relative flex min-h-screen w-full flex-col", manrope.variable, inter.variable)}>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[60] focus:rounded-md focus:bg-rs-accent focus:px-4 focus:py-2 focus:text-rs-accent-fg"
      >
        Skip to content
      </a>
      <MarketingHeader auth={auth} />
      <main id="main" className="flex-1">
        {children}
      </main>
      <MarketingFooter />
    </div>
  );
}
