// Shared dark two-column auth shell, used by BOTH the Stack Auth handler
// (/handler/[...stack], cloud) and the local auth pages (/auth/login,
// /auth/signup). LEFT: a centered card that wraps the auth form (`children`).
// RIGHT (lg+ only): a brand/value panel with the logo and proof points.
// Mobile collapses to the single card column. The form column scrolls and stays
// centered so tall (sign-up) forms never clip on short viewports. Palette is the
// app's blacks/greys with one warm CTA accent.

import { AudioLines, ChartNoAxesColumn } from "lucide-react";
import type { ReactNode } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { BRAND_NAME } from "@/lib/brand";

const HIGHLIGHTS = [
  "Hindi, Hinglish & English",
  "Inbound + outbound calls",
  "Any LLM, any voice",
];

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-screen w-full bg-background lg:grid-cols-2">
      {/* Form column (LEFT) — scrolls and stays centered so tall forms never
          clip. Carries the giant faded brand imprint along its bottom. */}
      <main className="auth-imprint flex min-h-screen flex-col overflow-y-auto">
        <div className="flex min-h-full items-center justify-center p-6 sm:p-10">
          <div className="w-full max-w-[29.5rem] space-y-4">
            <div className="space-y-6 rounded-2xl border border-border/60 bg-card/60 p-6 shadow-[0_24px_80px_-24px_rgba(0,0,0,0.9)] backdrop-blur sm:p-8">
              {/* Mobile-only wordmark (brand panel is hidden) */}
              <div className="lg:hidden">
                <BrandLogo className="h-7" />
              </div>
              {children}
            </div>
            <p className="text-center text-xs text-muted-foreground">
              <a href="/licenses" className="hover:underline">
                Open-source licenses
              </a>
            </p>
          </div>
        </div>
      </main>

      {/* Brand / value panel (RIGHT) — hidden on mobile. The glow artwork is public/auth-bg.jpg. */}
      <aside
        className="relative hidden flex-col justify-between overflow-hidden border-l border-border/60 bg-zinc-950 bg-[length:auto_100%] bg-[position:calc(100%+11vw)_center] bg-no-repeat p-10 lg:flex xl:p-14"
        style={{ backgroundImage: "url(/auth-bg.jpg)" }}
      >
        <div className="relative">
          <BrandLogo inverse className="h-8" />
        </div>

        {/* Floating proof points, pinned over the artwork */}
        <FloatingStat
          className="right-[17%] top-[22%]"
          icon={<AudioLines className="size-5 text-cta" aria-hidden />}
          title="24×7"
          caption="Always on"
        />
        <FloatingStat
          className="bottom-[27.5%] right-[7.5%]"
          icon={<ChartNoAxesColumn className="size-5 text-cta" aria-hidden />}
          title="More leads"
          caption="Higher conversions"
        />

        <div className="relative max-w-md space-y-5">
          <h1 className="text-4xl font-semibold leading-[1.1] tracking-tight text-zinc-50 xl:text-5xl">
            Your business&apos;s calling <span className="text-cta">agent.</span>
          </h1>
          <ul className="flex flex-wrap gap-2">
            {HIGHLIGHTS.map((point) => (
              <li
                key={point}
                className="rounded-full border border-white/10 bg-white/[0.04] px-3.5 py-1.5 text-sm font-medium text-zinc-300"
              >
                {point}
              </li>
            ))}
          </ul>
        </div>

        <div className="relative mb-6 max-w-lg space-y-2 xl:mb-8">
          <p className="text-sm text-zinc-400">
            {BRAND_NAME} answers your calls, books appointments, qualifies leads
            and follows up — 24x7, in the language your customers speak.
          </p>
        </div>
      </aside>
    </div>
  );
}

function FloatingStat({
  icon,
  title,
  caption,
  className,
}: {
  icon: ReactNode;
  title: string;
  caption: string;
  className: string;
}) {
  return (
    <div
      className={`absolute flex items-center gap-3.5 rounded-2xl border border-white/10 bg-black/40 px-5 py-4 backdrop-blur ${className}`}
    >
      {icon}
      <div className="leading-tight">
        <p className="text-[15px] font-semibold text-zinc-50">{title}</p>
        <p className="text-xs text-zinc-400">{caption}</p>
      </div>
    </div>
  );
}
