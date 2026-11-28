"use client";

import { Ban, Clock, LogOut, RefreshCw, ShieldOff } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { toast } from "sonner";

import {
  listMembershipsApiV1OrganizationsMembershipsGet,
  switchOrganizationApiV1OrganizationsMembershipsSwitchPost,
} from "@/client/sdk.gen";
import type { OrganizationMembershipResponse } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { type OrganizationStatus, usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { BRAND_NAME } from "@/lib/brand";

const COPY: Record<Exclude<OrganizationStatus, "approved">, { title: string; icon: typeof Clock }> = {
  pending: { title: "Your account is awaiting approval", icon: Clock },
  rejected: { title: "Your account wasn't approved", icon: Ban },
  suspended: { title: "Your account is suspended", icon: ShieldOff },
};

/**
 * Replaces the app with a status screen while the selected organization isn't
 * approved. The API refuses those requests anyway (403); this keeps the UI
 * from showing pages that can't load.
 */
export function OrganizationStatusGate({ children }: { children: ReactNode }) {
  const { organizationStatus, organizationStatusMessage, isSuperuser, loading, refresh } =
    usePermissions();
  const blocked =
    !loading && !isSuperuser && organizationStatus !== null && organizationStatus !== "approved";

  if (!blocked) return <>{children}</>;
  return (
    <BlockedScreen
      status={organizationStatus as Exclude<OrganizationStatus, "approved">}
      message={organizationStatusMessage}
      onCheckAgain={refresh}
    />
  );
}

function BlockedScreen({
  status,
  message,
  onCheckAgain,
}: {
  status: Exclude<OrganizationStatus, "approved">;
  message: string | null;
  onCheckAgain: () => Promise<void>;
}) {
  const { logout } = useAuth();
  const [checking, setChecking] = useState(false);
  const [otherTeams, setOtherTeams] = useState<OrganizationMembershipResponse[]>([]);
  const { title, icon: Icon } = COPY[status] ?? COPY.suspended;

  useEffect(() => {
    listMembershipsApiV1OrganizationsMembershipsGet().then((res) => {
      if (res.data) {
        setOtherTeams(res.data.filter((m) => !m.selected && m.status === "approved"));
      }
    });
  }, []);

  const checkAgain = async () => {
    setChecking(true);
    try {
      await onCheckAgain();
    } finally {
      setChecking(false);
    }
  };

  const switchTo = async (organizationId: number) => {
    const res = await switchOrganizationApiV1OrganizationsMembershipsSwitchPost({
      body: { organization_id: organizationId },
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't switch teams"));
      return;
    }
    window.location.href = "/after-sign-in";
  };

  return (
    <div className="app-surface flex min-h-screen w-full items-center justify-center px-6 py-12">
      <div className="w-full rounded-xl border border-border/60 bg-card p-8 text-center shadow-sm">
        <p className="mb-6 text-sm font-semibold text-muted-foreground">{BRAND_NAME}</p>
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-muted">
          <Icon className="h-6 w-6 text-muted-foreground" />
        </div>
        <h1 className="mb-2 text-xl font-semibold">{title}</h1>
        {message && <p className="mb-6 text-sm text-muted-foreground">{message}</p>}

        <div className="flex flex-col gap-2">
          {status === "pending" && (
            <Button onClick={() => void checkAgain()} disabled={checking}>
              <RefreshCw className={`mr-2 h-4 w-4 ${checking ? "animate-spin" : ""}`} />
              Check again
            </Button>
          )}
          {otherTeams.map((team) => (
            <Button key={team.id} variant="outline" onClick={() => void switchTo(team.id)}>
              Switch to {team.label}
            </Button>
          ))}
          <Button variant="ghost" onClick={() => logout()}>
            <LogOut className="mr-2 h-4 w-4" />
            Sign out
          </Button>
        </div>
      </div>
    </div>
  );
}
