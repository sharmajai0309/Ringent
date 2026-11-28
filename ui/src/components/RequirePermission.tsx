"use client";

import type { ReactNode } from "react";

import { type Permission, usePermissions } from "@/context/PermissionsContext";

/**
 * Renders ``children`` only for roles holding one of ``permissions``
 * (``fallback`` otherwise). Usable from server components. The API enforces
 * the same permissions; this only keeps the UI from offering what a role
 * can't do.
 */
export function RequirePermission({
  permission,
  children,
  fallback = null,
}: {
  permission: Permission | Permission[];
  children: ReactNode;
  fallback?: ReactNode;
}) {
  const { can, loading } = usePermissions();
  if (loading) return null;
  const permissions = Array.isArray(permission) ? permission : [permission];
  return <>{can(...permissions) ? children : fallback}</>;
}

/**
 * Page-level gate for a route's layout: a role without ``permission`` that
 * opens the URL directly gets an explanation instead of a page whose every
 * request the API rejects.
 */
export function PageRequiresPermission({
  permission,
  children,
}: {
  permission: Permission | Permission[];
  children: ReactNode;
}) {
  return (
    <RequirePermission
      permission={permission}
      fallback={
        <div className="container mx-auto p-6">
          <div className="rounded-xl border border-border/60 bg-card p-8 text-center shadow-sm">
          <h1 className="mb-2 text-3xl font-bold">You don&apos;t have access to this page</h1>
          <p className="text-muted-foreground">
            Your role doesn&apos;t include it. Ask the team owner or an admin if you need it.
          </p>
          </div>
        </div>
      }
    >
      {children}
    </RequirePermission>
  );
}
