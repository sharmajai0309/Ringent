"use client";

import {
  AlertTriangle,
  AudioLines,
  Brain,
  Building2,
  ChevronLeft,
  ChevronRight,
  CircleDollarSign,
  Contact,
  Database,
  FileText,
  Gauge,
  Home,
  Key,
  LayoutDashboard,
  LifeBuoy,
  LogOut,
  type LucideIcon,
  Megaphone,
  Phone,
  Plug,
  Rocket,
  Settings,
  Settings2,
  ShieldCheck,
  Store,
  TrendingUp,
  Workflow,
  Wrench,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React from "react";

import { BrandLogo } from "@/components/BrandLogo";
import { SidebarBusinessSwitcher } from "@/components/layout/SidebarBusinessSwitcher";
import { SidebarSetupProgress } from "@/components/layout/SidebarSetupProgress";
import { SidebarTeamSwitcher } from "@/components/layout/SidebarTeamSwitcher";
import ThemeToggle from "@/components/ThemeSwitcher";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useAppConfig } from "@/context/AppConfigContext";
import { useBusiness } from "@/context/BusinessContext";
import { type Permission, usePermissions } from "@/context/PermissionsContext";
import { useTelephonyConfigWarnings } from "@/context/TelephonyConfigWarningsContext";
import { ACCOUNT_TYPE_NAMES, isNavItemVisible } from "@/lib/account-type";
import type { LocalUser } from "@/lib/auth";
import { useAuth } from "@/lib/auth";
import { businessHome } from "@/lib/business";
import { cn } from "@/lib/utils";

export type SidebarNavItem = {
  title: string;
  url: string;
  icon: LucideIcon;
  showsTelephonyWarning?: boolean;
  /** Shown only to roles holding this permission. */
  requires?: Permission;
  /** Shown to roles holding any of these. */
  requiresAny?: Permission[];
  /** Opens the selected business's own home (its gym or real-estate dashboard). */
  home?: boolean;
};

export type SidebarNavSection = {
  label?: string;
  items: SidebarNavItem[];
  /** The group of pages that belong to the selected business. */
  business?: boolean;
};

const TELEPHONY_WARNING_COPY = "Action required";

export const NAV_SECTIONS: SidebarNavSection[] = [
  {
    label: "ACCOUNT",
    items: [
      {
        title: "Overview",
        url: "/overview",
        icon: Home,
      },
      {
        title: "Businesses",
        url: "/businesses",
        icon: Store,
      },
      {
        title: "Team",
        url: "/workspace",
        icon: Building2,
        requires: "team.view",
      },
      {
        title: "Integrations",
        url: "/integrations",
        icon: Plug,
        requires: "integrations.view",
      },
      {
        title: "Billing",
        url: "/billing",
        icon: CircleDollarSign,
        requires: "billing.view",
      },
      {
        title: "Subscription",
        url: "/subscription",
        icon: Gauge,
        requires: "billing.view",
      },
      {
        title: "Support",
        url: "/support",
        icon: LifeBuoy,
      },
    ],
  },
  {
    // Everything here belongs to the business chosen in the switcher above this group.
    label: "BUSINESS",
    business: true,
    items: [
      {
        title: "Business overview",
        url: "/crm",
        icon: LayoutDashboard,
        home: true,
        requiresAny: ["crm.contacts.view", "crm.leads.view", "crm.appointments.view"],
      },
      {
        title: "CRM",
        url: "/crm/contacts",
        icon: Contact,
        requiresAny: ["crm.contacts.view", "crm.leads.view", "crm.appointments.view"],
      },
      {
        title: "AI agents",
        url: "/workflow",
        icon: Workflow,
      },
      {
        title: "Campaigns",
        url: "/campaigns",
        icon: Megaphone,
      },
      {
        title: "Telephony",
        url: "/telephony-configurations",
        icon: Phone,
        requires: "telephony.view",
        showsTelephonyWarning: true,
      },
      {
        title: "Knowledge base",
        url: "/files",
        icon: Database,
      },
      {
        title: "Call recordings",
        url: "/recordings",
        icon: AudioLines,
      },
      {
        title: "Analytics",
        url: "/reports",
        icon: FileText,
      },
      {
        title: "Business settings",
        url: "/crm/settings",
        icon: Settings2,
        requires: "crm.settings.manage",
      },
    ],
  },
  {
    label: "BUILDER TOOLS",
    items: [
      {
        title: "Quick setup",
        url: "/setup",
        icon: Rocket,
        requires: "telephony.manage",
      },
      {
        title: "Models",
        url: "/model-configurations",
        icon: Brain,
      },
      {
        title: "Tools",
        url: "/tools",
        icon: Wrench,
      },
      {
        title: "Agent runs",
        url: "/usage",
        icon: TrendingUp,
      },
      {
        title: "Developers",
        url: "/api-keys",
        icon: Key,
        requires: "api_keys.manage",
      },
    ],
  },
];

export function AppSidebar() {
  const pathname = usePathname();
  const router = useRouter();
  const { state, isMobile, setOpenMobile } = useSidebar();
  const { provider, logout, user } = useAuth();
  const { can, isSuperuser, accountType } = usePermissions();
  const { config } = useAppConfig();
  const { current: currentBusiness } = useBusiness();
  const {
    telnyxMissingWebhookPublicKeyCount,
    vonageMissingSignatureSecretCount,
  } = useTelephonyConfigWarnings();
  const hasTelephonyWarning =
    telnyxMissingWebhookPublicKeyCount > 0 ||
    vonageMissingSignatureSecretCount > 0;
  const isCollapsed = !isMobile && state === "collapsed";

  // Version info from app config context
  const versionInfo = config ? { ui: config.uiVersion, api: config.apiVersion } : null;


  const isActive = (path: string) => pathname.startsWith(path);

  const handleMobileNavClick = () => {
    if (isMobile) {
      setOpenMobile(false);
    }
  };

  const SidebarLink = ({ item: base }: { item: SidebarNavItem }) => {
    const item = base.home ? { ...base, url: businessHome(currentBusiness?.template_key) } : base;
    const isItemActive = item.home ? pathname === item.url : isActive(item.url);
    const Icon = item.icon;
    const showWarningDot = item.showsTelephonyWarning && hasTelephonyWarning;
    const tooltip = {
      children: (
        <div className="notranslate" translate="no">
          <p>{item.title}</p>
          {showWarningDot && (
            <p className="text-amber-600 dark:text-amber-400">{TELEPHONY_WARNING_COPY}</p>
          )}
        </div>
      ),
    };
    const warningIndicator = (
      <AlertTriangle
        aria-label="Action required on a telephony configuration"
        className={cn(
          "text-amber-500",
          isCollapsed ? "absolute -right-0.5 -top-0.5 h-3 w-3" : "ml-auto h-3.5 w-3.5"
        )}
      />
    );

    return (
      <SidebarMenuButton
        asChild
        tooltip={tooltip}
        className={cn(
          "rounded-xl transition-colors hover:bg-accent hover:text-accent-foreground",
          isItemActive &&
            "bg-cta/15 font-semibold text-foreground hover:bg-cta/20 hover:text-foreground"
        )}
      >
        <Link
          href={item.url}
          onClick={handleMobileNavClick}
          className={cn("relative", isCollapsed && "justify-center")}
          translate="no"
        >
          {isItemActive && !isCollapsed && (
            <span
              className="absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full bg-cta"
              aria-hidden
            />
          )}
          <Icon
            className={cn(
              "h-4 w-4 shrink-0",
              isItemActive && "text-cta drop-shadow-[0_0_6px_rgba(240,170,70,0.8)]"
            )}
          />
          <span
            className={cn("notranslate min-w-0 flex-1 truncate", isCollapsed && "sr-only")}
            translate="no"
          >
            {item.title}
          </span>
          {showWarningDot && (
            isCollapsed ? (
              warningIndicator
            ) : (
              <Tooltip>
                <TooltipTrigger asChild>
                  {warningIndicator}
                </TooltipTrigger>
                <TooltipContent side="right">
                  <p>{TELEPHONY_WARNING_COPY}</p>
                </TooltipContent>
              </Tooltip>
            )
          )}
        </Link>
      </SidebarMenuButton>
    );
  };

  // Footer identity trigger: avatar initials only (no name), in a subtle
  // bordered circle. Same treatment expanded and collapsed.
  const displayIdentity =
    user?.displayName ||
    (user as { primaryEmail?: string } | undefined)?.primaryEmail ||
    (user as LocalUser | undefined)?.email ||
    "";
  const userInitials =
    displayIdentity
      .split(/[\s@]/)
      .filter(Boolean)
      .slice(0, 2)
      .map((s: string) => s[0]?.toUpperCase())
      .join("") || "U";

  const userChipTrigger = (
    <Button aria-label="Account menu"
      variant="ghost"
      size="icon"
      className="h-7 w-7 shrink-0 cursor-pointer rounded-full border border-border/80 bg-muted/40 hover:bg-muted/60"
    >
      <span className="text-xs font-medium">{userInitials}</span>
    </Button>
  );


  return (
    <Sidebar collapsible="icon" variant="floating" className="app-sidebar-dock py-4">
      <SidebarHeader className="px-2 py-3 notranslate" translate="no">
        <div className="flex items-center justify-between">
          <div className={cn("flex items-center gap-2", isCollapsed && "hidden")}>
            <Link
              href="/"
              className="notranslate flex items-center gap-2 px-1"
              translate="no"
            >
              <BrandLogo mark className="h-6" />
              {versionInfo && (
                <span
                  className="notranslate text-xs font-normal text-muted-foreground"
                  translate="no"
                >
                  v{versionInfo.ui}
                </span>
              )}
            </Link>
          </div>

          <SidebarTrigger className={cn("hover:bg-accent", isCollapsed && "mx-auto")}>
            {isCollapsed ? (
              <ChevronRight className="h-4 w-4" />
            ) : (
              <ChevronLeft className="h-4 w-4" />
            )}
          </SidebarTrigger>
        </div>

        {provider === "stack" && (
          <div className={cn("mt-3 notranslate", isCollapsed && "hidden")} translate="no">
            <SidebarTeamSwitcher />
          </div>
        )}
      </SidebarHeader>

      <SidebarContent className={cn("notranslate", isCollapsed && "px-0")} translate="no">
        {NAV_SECTIONS.map((section, index) => (
          <SidebarGroup
            key={section.label ?? "section"}
            className={index === 0 ? "mt-2" : "mt-6"}
          >
            {section.business && (
              <div className={cn("mb-2 px-1", isCollapsed && "px-0")}>
                <SidebarBusinessSwitcher collapsed={isCollapsed} />
              </div>
            )}
            {section.label && !section.business && (
              <SidebarGroupLabel
                className={cn(
                  "notranslate text-xs font-semibold uppercase tracking-wider text-muted-foreground",
                  isCollapsed && "hidden"
                )}
                translate="no"
              >
                {section.label}
              </SidebarGroupLabel>
            )}
            <SidebarMenu>
              {section.items
                .filter(
                  (item) =>
                    (!item.requires || can(item.requires)) &&
                    (!item.requiresAny || can(...item.requiresAny)) &&
                    isNavItemVisible(accountType, item.url)
                )
                .map((item) => (
                <SidebarMenuItem key={item.title}>
                  <SidebarLink item={item} />
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroup>
        ))}
      </SidebarContent>

      <SidebarFooter
        className={cn("p-3 notranslate", isCollapsed && "p-2")}
        translate="no"
      >
        <div className="space-y-2">
          {accountType === "business" && <SidebarSetupProgress collapsed={isCollapsed} />}
          {accountType && !isCollapsed && (
            <p className="px-2 text-xs text-muted-foreground">{ACCOUNT_TYPE_NAMES[accountType]}</p>
          )}
          {provider !== "stack" && (
            <div
              className={cn(
                "flex items-center justify-between gap-1 rounded-full border border-border/60 bg-muted/30 p-1",
                isCollapsed && "flex-col"
              )}
            >
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  {userChipTrigger}
                </DropdownMenuTrigger>
                <DropdownMenuContent side="top" align="start" className="w-56">
                  <DropdownMenuLabel className="font-normal">
                    <div className="flex flex-col space-y-1">
                      {(user as LocalUser | undefined)?.email && (
                        <p className="text-xs text-muted-foreground">{(user as LocalUser).email}</p>
                      )}
                    </div>
                  </DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  {isSuperuser && (
                    <DropdownMenuItem onClick={() => router.push("/superadmin")} className="cursor-pointer">
                      <ShieldCheck className="mr-2 h-4 w-4" />
                      Super Admin
                    </DropdownMenuItem>
                  )}
                  <DropdownMenuItem onClick={() => router.push("/settings")} className="cursor-pointer">
                    <Settings className="mr-2 h-4 w-4" />
                    Platform Settings
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => logout()} className="cursor-pointer">
                    <LogOut className="mr-2 h-4 w-4" />
                    Sign out
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          )}

          {provider === "stack" && (
            <div
              className={cn(
                "flex items-center justify-between gap-1 rounded-full border border-border/60 bg-muted/30 p-1",
                isCollapsed && "flex-col"
              )}
            >
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  {userChipTrigger}
                </DropdownMenuTrigger>
                <DropdownMenuContent side="top" align="start" className="w-56">
                  <DropdownMenuLabel className="font-normal">
                    <div className="flex flex-col space-y-1">
                      {user?.displayName && (
                        <p className="text-sm font-medium">{user.displayName}</p>
                      )}
                      {(user as { primaryEmail?: string })?.primaryEmail && (
                        <p className="text-xs text-muted-foreground">{(user as { primaryEmail?: string }).primaryEmail}</p>
                      )}
                    </div>
                  </DropdownMenuLabel>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem onClick={() => router.push("/handler/account-settings")} className="cursor-pointer">
                    <Settings className="mr-2 h-4 w-4" />
                    Account settings
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => router.push("/settings")} className="cursor-pointer">
                    <Settings className="mr-2 h-4 w-4" />
                    Platform Settings
                  </DropdownMenuItem>
                  <DropdownMenuItem onClick={() => logout()} className="cursor-pointer">
                    <LogOut className="mr-2 h-4 w-4" />
                    Sign out
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          )}

          <div className="mt-1 flex justify-center">
            <Tooltip>
              <TooltipTrigger asChild>
                <div className="notranslate" translate="no">
                  <ThemeToggle
                    showLabel={false}
                    className="rounded-full hover:bg-accent hover:text-accent-foreground"
                  />
                </div>
              </TooltipTrigger>
              <TooltipContent side={isCollapsed ? "right" : "top"}>
                <p>Toggle theme</p>
              </TooltipContent>
            </Tooltip>
          </div>
        </div>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}
