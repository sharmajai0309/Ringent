"use client";

import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { getCurrentUserApiV1AuthMeGet } from "@/client/sdk.gen";
import type { AccountType } from "@/lib/account-type";
import { useAuth } from "@/lib/auth";

/**
 * Team-role permissions (mirrors api/services/auth/permissions.py).
 * The API enforces them; the UI uses them to hide what a role can't do.
 */
export type Permission =
  | "agents.view"
  | "agents.edit"
  | "agents.test"
  | "calls.view"
  | "campaigns.view"
  | "campaigns.manage"
  | "tools.manage"
  | "models.manage"
  | "telephony.view"
  | "telephony.manage"
  | "compliance.manage"
  | "settings.manage"
  | "api_keys.manage"
  | "billing.view"
  | "billing.manage"
  | "team.view"
  | "team.manage"
  | "audit.view"
  | "crm.contacts.view"
  | "crm.contacts.manage"
  | "crm.contacts.delete"
  | "crm.leads.view"
  | "crm.leads.manage"
  | "crm.appointments.view"
  | "crm.appointments.manage"
  | "crm.activities.manage"
  | "crm.assignments.manage"
  | "crm.staff.manage"
  | "crm.settings.manage"
  | "crm.payments.view"
  | "knowledge.read"
  | "knowledge.manage"
  | "integrations.view"
  | "integrations.manage";

export type TeamRole =
  | "owner"
  | "admin"
  | "manager"
  | "developer"
  | "supervisor"
  | "sales"
  | "front_desk"
  | "staff"
  | "trainer"
  | "viewer";

/** Platform approval of the selected organization (api/services/organization_status.py). */
export type OrganizationStatus = "pending" | "approved" | "rejected" | "suspended";

type PermissionsValue = {
  role: TeamRole | null;
  loading: boolean;
  isSuperuser: boolean;
  organizationStatus: OrganizationStatus | null;
  /** Why the app is blocked, when the organization isn't approved. */
  organizationStatusMessage: string | null;
  /** What the workspace is for (business, developer, enterprise) and whether Ringent locked it. */
  accountType: AccountType | null;
  accountTypeLocked: boolean;
  /** False until the first-run profile steps are done; null while unknown. */
  profileCompleted: boolean | null;
  /** True if the user holds any of the given permissions. */
  can: (...permissions: Permission[]) => boolean;
  refresh: () => Promise<void>;
};

const PermissionsContext = createContext<PermissionsValue>({
  role: null,
  loading: true,
  isSuperuser: false,
  organizationStatus: null,
  organizationStatusMessage: null,
  accountType: null,
  accountTypeLocked: false,
  profileCompleted: null,
  can: () => false,
  refresh: async () => {},
});

export function PermissionsProvider({ children }: { children: ReactNode }) {
  const { user, loading: authLoading } = useAuth();
  const [role, setRole] = useState<TeamRole | null>(null);
  const [granted, setGranted] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [isSuperuser, setIsSuperuser] = useState(false);
  const [organizationStatus, setOrganizationStatus] = useState<OrganizationStatus | null>(null);
  const [organizationStatusMessage, setOrganizationStatusMessage] = useState<string | null>(null);
  const [accountType, setAccountType] = useState<AccountType | null>(null);
  const [accountTypeLocked, setAccountTypeLocked] = useState(false);
  const [profileCompleted, setProfileCompleted] = useState<boolean | null>(null);

  /** Returns false when the permissions could not be fetched. */
  const load = useCallback(async () => {
    try {
      const res = await getCurrentUserApiV1AuthMeGet();
      if (!res.data) return false;
      setRole((res.data.role as TeamRole | null) ?? null);
      setGranted(new Set(res.data.permissions ?? []));
      setIsSuperuser(res.data.is_superuser ?? false);
      setOrganizationStatus((res.data.organization_status as OrganizationStatus | null) ?? null);
      setOrganizationStatusMessage(res.data.organization_status_message ?? null);
      setAccountType(res.data.account_type ?? null);
      setAccountTypeLocked(res.data.account_type_locked ?? false);
      setProfileCompleted(res.data.profile_completed ?? null);
      return true;
    } catch {
      return false;
    } finally {
      setLoading(false);
    }
  }, []);

  const refresh = useCallback(async () => {
    await load();
  }, [load]);

  useEffect(() => {
    if (authLoading) return;
    if (!user) {
      setLoading(false);
      return;
    }
    // With no permissions loaded every `can()` is false and the whole app is
    // hidden, so a failed request is retried rather than left that way.
    let cancelled = false;
    void (async () => {
      for (const delayMs of [0, 1000, 3000, 8000]) {
        if (delayMs) await new Promise((resolve) => setTimeout(resolve, delayMs));
        if (cancelled || (await load())) return;
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [authLoading, user, load]);

  const value = useMemo<PermissionsValue>(
    () => ({
      role,
      loading,
      isSuperuser,
      organizationStatus,
      organizationStatusMessage,
      accountType,
      accountTypeLocked,
      profileCompleted,
      can: (...permissions) => permissions.some((p) => granted.has(p)),
      refresh,
    }),
    [role, loading, isSuperuser, organizationStatus, organizationStatusMessage, accountType, accountTypeLocked, profileCompleted, granted, refresh],
  );

  return <PermissionsContext.Provider value={value}>{children}</PermissionsContext.Provider>;
}

export function usePermissions(): PermissionsValue {
  return useContext(PermissionsContext);
}
