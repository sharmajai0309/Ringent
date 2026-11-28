"use client";

import { AlertTriangle, Menu, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { ReactNode, useEffect } from "react";

import { EmailVerificationBanner } from "@/components/EmailVerificationBanner";
import { OrganizationStatusGate } from "@/components/OrganizationStatusGate";
import { Button } from "@/components/ui/button";
import { SidebarInset, SidebarProvider, useSidebar } from "@/components/ui/sidebar";
import { useAppConfig } from "@/context/AppConfigContext";
import { usePermissions } from "@/context/PermissionsContext";
import { BRAND_NAME } from "@/lib/brand";

import { AppSidebar } from "./AppSidebar";
import { CommandPalette, OPEN_PALETTE_EVENT } from "./CommandPalette";

function AppHeader() {
  const { toggleSidebar } = useSidebar();

  return (
    <header className="sticky top-[var(--event-banner-h,0px)] z-50 flex items-center justify-between border-b border-border/60 bg-background/70 px-4 py-2 backdrop-blur-md supports-[backdrop-filter]:bg-background/55">
      <div className="flex items-center gap-3">
        <Button variant="ghost" size="icon" onClick={toggleSidebar} aria-label="Open menu" className="max-md:size-11 md:hidden">
          <Menu className="h-5 w-5" />
        </Button>
        <Link href="/" className="inline-flex min-h-11 items-center text-lg font-bold md:hidden">{BRAND_NAME}</Link>
      </div>
      <Button
        variant="outline"
        size="sm"
        onClick={() => window.dispatchEvent(new Event(OPEN_PALETTE_EVENT))}
        aria-label="Search pages and actions"
        className="text-muted-foreground max-md:min-h-11 max-md:min-w-11"
      >
        <Search className="h-4 w-4" aria-hidden />
        <span className="hidden sm:inline">Search</span>
        <kbd className="hidden rounded border px-1.5 text-xs sm:inline">Ctrl K</kbd>
      </Button>
    </header>
  );
}

function BackendStatusBanner() {
  const { config, loading, refresh } = useAppConfig();

  if (!config || config.backendStatus === "reachable") {
    return null;
  }

  const backendUrl = config.backendUrl && config.backendUrl !== "unknown"
    ? config.backendUrl
    : "the configured backend";
  const message = config.backendMessage || `Backend is not reachable at ${backendUrl}.`;

  return (
    <div
      role="alert"
      className="border-b border-amber-300 bg-amber-50 px-4 py-3 text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-100"
    >
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex min-w-0 items-start gap-3">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0" />
          <div className="min-w-0">
            <p className="text-sm font-semibold">Backend connection failed</p>
            <p className="break-words text-sm">{message}</p>
          </div>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void refresh()}
          disabled={loading}
          className="h-8 shrink-0 border-amber-400 bg-transparent text-amber-950 hover:bg-amber-100 dark:border-amber-700 dark:text-amber-100 dark:hover:bg-amber-900/40"
        >
          <RefreshCw className="h-4 w-4" />
          Retry
        </Button>
      </div>
    </div>
  );
}

interface AppLayoutProps {
  children: ReactNode;
  headerActions?: ReactNode;
  stickyTabs?: ReactNode;
}

const AppLayout: React.FC<AppLayoutProps> = ({
  children,
  headerActions,
  stickyTabs,
}) => {
  const pathname = usePathname();
  const router = useRouter();
  const { profileCompleted, can, loading: permissionsLoading } = usePermissions();

  // Whoever sets the company up finishes the first-run steps before using the app.
  // Settings stays reachable, and so does everything outside the app shell.
  const mustFinishProfile =
    !permissionsLoading
    && profileCompleted === false
    && can("settings.manage")
    && pathname !== "/"
    && !pathname.startsWith("/auth")
    && !pathname.startsWith("/handler")
    && !pathname.startsWith("/onboarding")
    && !pathname.startsWith("/settings");
  useEffect(() => {
    if (mustFinishProfile) router.replace("/onboarding");
  }, [mustFinishProfile, router]);

  // Check if current route should have sidebar
  // Hide sidebar for root (/), /handler routes (Stack Auth routes), /auth routes
  // and the public /licenses page.
  const shouldShowSidebar =
    pathname !== "/"
    && !pathname.startsWith("/handler")
    && !pathname.startsWith("/auth")
    && !pathname.startsWith("/onboarding")
    && pathname !== "/licenses";

  // Only match the exact editor page /workflow/<id>, not sub-routes like /workflow/<id>/runs
  const isWorkflowEditor = /^\/workflow\/\d+$/.test(pathname);

  // Always render SidebarProvider to keep the component tree shape consistent
  // across route changes (avoids React hooks ordering violations during navigation).
  return (
    <SidebarProvider defaultOpen>
      {shouldShowSidebar ? (
        <OrganizationStatusGate>
          <div className="flex min-h-screen w-full">
            <AppSidebar />
            {/* min-w-0: a wide table scrolls inside its own box instead of pushing the page sideways (tablet width) */}
            <SidebarInset className="min-w-0 flex-1">
              <CommandPalette />
              <BackendStatusBanner />
              <EmailVerificationBanner />
              {!isWorkflowEditor && <AppHeader />}
              {/* Optional header area for specific pages */}
              {headerActions && (
                <header className="sticky top-[var(--event-banner-h,0px)] z-50 w-full border-b border-border/60 bg-background/70 backdrop-blur-md supports-[backdrop-filter]:bg-background/55">
                  <div className="container mx-auto px-4 py-4">
                    <div className="flex items-center justify-center">
                      {headerActions}
                    </div>
                  </div>
                </header>
              )}

              {/* Optional sticky tabs */}
              {stickyTabs && (
                <div className="sticky top-[var(--event-banner-h,0px)] z-40 bg-[#2a2e39] border-b border-gray-700">
                  <div className="container mx-auto px-4">
                    <div className="flex items-center justify-center py-2">
                      {stickyTabs}
                    </div>
                  </div>
                </div>
              )}

              {/* Main content area */}
              <main className="app-surface flex-1">
                {children}
              </main>
            </SidebarInset>
          </div>
        </OrganizationStatusGate>
      ) : (
        <div className="app-surface w-full flex-1">
          <BackendStatusBanner />
          {children}
        </div>
      )}
    </SidebarProvider>
  );
};

export default AppLayout;
