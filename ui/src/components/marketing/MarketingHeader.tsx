"use client";

import { ArrowUpRight, ChevronDown, Menu, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";

import { BrandLogo } from "@/components/BrandLogo";
import type { MarketingAuth } from "@/lib/marketing/auth-links";
import { cn } from "@/lib/utils";

import { ButtonLink } from "./primitives";
import { NAV, type NavGroup, type NavLink } from "./site-config";

function NavAnchor({
  link,
  className,
  onNavigate,
  children,
}: {
  link: NavLink;
  className?: string;
  onNavigate: () => void;
  children: React.ReactNode;
}) {
  if (link.external) {
    return (
      <a
        href={link.href}
        target="_blank"
        rel="noopener noreferrer"
        className={className}
        onClick={onNavigate}
      >
        {children}
      </a>
    );
  }
  return (
    <Link href={link.href} className={className} onClick={onNavigate}>
      {children}
    </Link>
  );
}

function DesktopGroup({
  group,
  open,
  onOpen,
  onClose,
  onHoverEnd,
  onToggle,
}: {
  group: NavGroup;
  open: boolean;
  onOpen: () => void;
  /** Close regardless of how the menu was opened. */
  onClose: () => void;
  /** The pointer left the menu: closes it only if it was opened by hover. */
  onHoverEnd: () => void;
  onToggle: () => void;
}) {
  // Stable id from the label (not useId()), so server and browser markup match.
  const panelId = `nav-menu-${group.label.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
  const wrapperRef = useRef<HTMLDivElement>(null);
  const triggerClass =
    "inline-flex h-11 items-center gap-1 rounded-md px-3 text-[14.5px] font-medium text-rs-text-2 transition-colors hover:text-rs-text";

  if (!group.items) {
    return (
      <NavAnchor
        link={{ label: group.label, href: group.href ?? "/", external: group.external }}
        className={triggerClass}
        onNavigate={onClose}
      >
        {group.label}
        {group.external ? <ArrowUpRight className="size-3.5" aria-hidden /> : null}
        {group.external ? <span className="sr-only">(opens in a new tab)</span> : null}
      </NavAnchor>
    );
  }

  return (
    <div
      ref={wrapperRef}
      className="relative"
      // Pointer users get hover-to-open; keyboard and touch users use the button.
      onMouseEnter={() => {
        // Touch taps fire a synthetic mouseenter before the click; opening here
        // too would make the click toggle it straight back shut.
        if (window.matchMedia("(hover: hover)").matches) onOpen();
      }}
      onMouseLeave={onHoverEnd}
      onBlur={(event) => {
        if (!wrapperRef.current?.contains(event.relatedTarget as Node | null)) onClose();
      }}
    >
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={onToggle}
        className={cn(triggerClass, open && "text-rs-text")}
      >
        {group.label}
        <ChevronDown
          className={cn("size-3.5 transition-transform duration-150", open && "rotate-180")}
          aria-hidden
        />
      </button>
      <div
        id={panelId}
        hidden={!open}
        className="absolute left-0 top-full z-50 w-[22rem] pt-2"
      >
        <ul className="rounded-xl border border-rs-border-strong bg-rs-elevated p-2 shadow-[0_18px_40px_-16px_rgba(0,0,0,0.8)]">
          {group.items.map((item) => (
            <li key={item.label}>
              <NavAnchor
                link={item}
                onNavigate={onClose}
                className="flex items-start justify-between gap-3 rounded-lg px-3 py-2.5 transition-colors hover:bg-rs-surface"
              >
                <span>
                  <span className="block text-[14.5px] font-medium text-rs-text">{item.label}</span>
                  {item.description ? (
                    <span className="mt-0.5 block text-[13px] leading-snug text-rs-muted">
                      {item.description}
                    </span>
                  ) : null}
                </span>
                {item.external ? (
                  <>
                    <ArrowUpRight className="mt-0.5 size-4 shrink-0 text-rs-muted" aria-hidden />
                    <span className="sr-only">(opens in a new tab)</span>
                  </>
                ) : null}
              </NavAnchor>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

export function MarketingHeader({ auth }: { auth: MarketingAuth }) {
  const pathname = usePathname();
  // `pinned` is true once a menu was opened by click or keyboard: hover alone
  // opens a menu temporarily, and a click on it must keep it open, not undo it.
  const [openGroup, setOpenGroup] = useState<{ label: string; pinned: boolean } | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const headerRef = useRef<HTMLElement>(null);
  const mobileId = "mobile-menu";

  const closeAll = useCallback(() => {
    setOpenGroup(null);
    setMobileOpen(false);
  }, []);

  useEffect(() => {
    closeAll();
  }, [pathname, closeAll]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") closeAll();
    }
    function onPointerDown(event: PointerEvent) {
      if (headerRef.current && !headerRef.current.contains(event.target as Node)) closeAll();
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, [closeAll]);

  return (
    <header
      ref={headerRef}
      className="sticky top-[var(--event-banner-h,0px)] z-50 border-b border-rs-border bg-rs-bg/95 backdrop-blur-sm"
    >
      <div className="mx-auto flex h-16 w-full max-w-[1200px] items-center gap-4 px-5 sm:px-8">
        <Link href="/" aria-label="Ringent home" className="flex min-h-11 shrink-0 items-center" onClick={closeAll}>
          <BrandLogo inverse className="h-7" />
        </Link>

        <nav aria-label="Main" className="ml-6 hidden items-center gap-0.5 lg:flex">
          {NAV.map((group) => (
            <DesktopGroup
              key={group.label}
              group={group}
              open={openGroup?.label === group.label}
              onOpen={() =>
                setOpenGroup((current) => (current?.pinned ? current : { label: group.label, pinned: false }))
              }
              onClose={() => setOpenGroup((current) => (current?.label === group.label ? null : current))}
              onHoverEnd={() =>
                setOpenGroup((current) =>
                  current?.label === group.label && !current.pinned ? null : current,
                )
              }
              onToggle={() =>
                setOpenGroup((current) =>
                  current?.label === group.label && current.pinned
                    ? null
                    : { label: group.label, pinned: true },
                )
              }
            />
          ))}
        </nav>

        <div className="ml-auto flex items-center gap-2">
          {auth.signedIn ? (
            <ButtonLink href={auth.startHref} className="min-h-11 px-4 text-[14.5px]">
              Open dashboard
            </ButtonLink>
          ) : (
            <>
              <Link
                href={auth.signInHref}
                className="hidden h-11 items-center rounded-md px-3 text-[14.5px] font-medium text-rs-text-2 transition-colors hover:text-rs-text sm:inline-flex"
              >
                Sign in
              </Link>
              <ButtonLink href={auth.startHref} className="min-h-11 px-4 text-[14.5px]">
                Start building
              </ButtonLink>
            </>
          )}
          <button
            type="button"
            aria-expanded={mobileOpen}
            aria-controls={mobileId}
            aria-label={mobileOpen ? "Close menu" : "Open menu"}
            onClick={() => setMobileOpen((value) => !value)}
            className="inline-flex size-11 items-center justify-center rounded-md text-rs-text-2 transition-colors hover:text-rs-text lg:hidden"
          >
            {mobileOpen ? <X className="size-5" aria-hidden /> : <Menu className="size-5" aria-hidden />}
          </button>
        </div>
      </div>

      <div
        id={mobileId}
        hidden={!mobileOpen}
        className="max-h-[calc(100dvh-4rem)] overflow-y-auto overscroll-contain border-t border-rs-border bg-rs-bg lg:hidden"
      >
        <nav aria-label="Mobile" className="mx-auto max-w-[1200px] px-5 py-4 sm:px-8">
          {NAV.map((group) => (
            <div key={group.label} className="border-b border-rs-border py-3 last:border-b-0">
              {group.items ? (
                <>
                  <p className="px-1 pb-1 font-mono text-[12px] uppercase tracking-[0.12em] text-rs-muted">
                    {group.label}
                  </p>
                  <ul>
                    {group.items.map((item) => (
                      <li key={item.label}>
                        <NavAnchor
                          link={item}
                          onNavigate={closeAll}
                          className="flex min-h-11 items-center justify-between rounded-md px-1 text-[15.5px] text-rs-text"
                        >
                          {item.label}
                          {item.external ? (
                            <>
                              <ArrowUpRight className="size-4 text-rs-muted" aria-hidden />
                              <span className="sr-only">(opens in a new tab)</span>
                            </>
                          ) : null}
                        </NavAnchor>
                      </li>
                    ))}
                  </ul>
                </>
              ) : (
                <NavAnchor
                  link={{ label: group.label, href: group.href ?? "/", external: group.external }}
                  onNavigate={closeAll}
                  className="flex min-h-11 items-center justify-between rounded-md px-1 text-[15.5px] font-medium text-rs-text"
                >
                  {group.label}
                  {group.external ? (
                    <>
                      <ArrowUpRight className="size-4 text-rs-muted" aria-hidden />
                      <span className="sr-only">(opens in a new tab)</span>
                    </>
                  ) : null}
                </NavAnchor>
              )}
            </div>
          ))}
          {!auth.signedIn ? (
            <div className="pt-4">
              <Link
                href={auth.signInHref}
                onClick={closeAll}
                className="flex min-h-11 items-center rounded-md px-1 text-[15.5px] font-medium text-rs-text"
              >
                Sign in
              </Link>
            </div>
          ) : null}
        </nav>
      </div>
    </header>
  );
}
