"use client";

import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import { listAuditLogApiV1OrganizationsAuditLogGet } from "@/client/sdk.gen";
import type { AuditEventResponse } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { detailFromError } from "@/lib/apiError";

const PAGE_SIZE = 25;

const FILTERS: { value: string; label: string }[] = [
  { value: "all", label: "All activity" },
  { value: "auth.", label: "Sign-ins & security" },
  { value: "team.", label: "Team & roles" },
  { value: "api_key.", label: "API keys" },
  { value: "settings.", label: "Settings" },
  { value: "telephony.", label: "Telephony" },
  { value: "models.", label: "Models" },
  { value: "compliance.", label: "Do-not-call list" },
];

const ACTION_LABELS: Record<string, string> = {
  "auth.sign_in": "Signed in",
  "auth.sign_in_failed": "Failed sign-in",
  "auth.sign_in_locked": "Account locked (too many failed sign-ins)",
  "auth.sign_up": "Signed up",
  "auth.password_reset": "Reset password",
  "auth.email_verified": "Verified email",
  "auth.signed_out_everywhere": "Signed out on every device",
  "auth.mfa_enabled": "Turned on two-factor",
  "auth.mfa_disabled": "Turned off two-factor",
  "auth.mfa_failed": "Wrong two-factor code",
  "auth.mfa_recovery_code_used": "Used a recovery code",
  "team.invite_sent": "Sent an invite",
  "team.invite_cancelled": "Cancelled an invite",
  "team.invite_accepted": "Joined the team",
  "team.member_removed": "Removed a member",
  "team.member_left": "Left the team",
  "team.role_changed": "Changed a role",
  "team.ownership_transferred": "Handed over ownership",
  "api_key.created": "Created an API key",
  "api_key.archived": "Archived an API key",
  "api_key.reactivated": "Reactivated an API key",
  "settings.changed": "Changed settings",
  "telephony.changed": "Changed telephony",
  "models.changed": "Changed models",
  "compliance.do_not_call_changed": "Changed the do-not-call list",
  "platform.organization_status_changed": "Account status changed by Ringent",
  "settings.account_type_changed": "Changed the account type",
  "platform.account_type_changed": "Account type set by Ringent",
  "platform.settings_changed": "Platform setting changed by Ringent",
  "settings.profile_updated": "Updated the company profile",
};

const WARNING_ACTIONS = new Set([
  "auth.sign_in_failed",
  "auth.sign_in_locked",
  "auth.mfa_failed",
  "auth.mfa_disabled",
]);

function describeDetails(event: AuditEventResponse): string | null {
  const details = (event.details ?? {}) as Record<string, unknown>;
  // A write that did not go through must not read like one that did.
  if (details.outcome === "rejected" || details.outcome === "failed") {
    return `${details.outcome}${details.status ? ` (${details.status})` : ""}: ${details.method ?? ""} ${details.path ?? ""}`;
  }
  if (
    event.action === "team.role_changed" ||
    event.action === "team.ownership_transferred" ||
    event.action === "platform.organization_status_changed" ||
    event.action === "settings.account_type_changed" ||
    event.action === "platform.account_type_changed"
  ) {
    return `${details.from ?? "?"} → ${details.to ?? "?"}`;
  }
  if (event.action === "team.invite_sent" && details.role) return `as ${details.role}`;
  if (typeof details.path === "string") return `${details.method ?? ""} ${details.path}`;
  if (details.two_factor) return "with two-factor";
  return null;
}

export function AuditLogSection() {
  const [items, setItems] = useState<AuditEventResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [filter, setFilter] = useState("all");

  const load = useCallback(async (pageIndex: number, action: string) => {
    const res = await listAuditLogApiV1OrganizationsAuditLogGet({
      query: {
        action: action === "all" ? undefined : action,
        limit: PAGE_SIZE,
        offset: pageIndex * PAGE_SIZE,
      },
    });
    if (res.error || !res.data) {
      toast.error(detailFromError(res.error, "Couldn't load the audit log"));
      return;
    }
    setItems(res.data.items);
    setTotal(res.data.total);
  }, []);

  useEffect(() => {
    void load(page, filter);
  }, [load, page, filter]);

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-3">
      <Select
        value={filter}
        onValueChange={(value) => {
          setFilter(value);
          setPage(0);
        }}
      >
        <SelectTrigger className="w-56" aria-label="Filter activity">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {FILTERS.map((f) => (
            <SelectItem key={f.value} value={f.value}>
              {f.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>

      {items.length === 0 ? (
        <p className="py-4 text-center text-sm text-muted-foreground">No activity yet.</p>
      ) : (
        <div className="divide-y rounded-md border" data-testid="audit-log">
          {items.map((event) => {
            const extra = describeDetails(event);
            return (
              <div key={event.id} className="flex flex-wrap items-baseline justify-between gap-2 px-3 py-2 text-sm">
                <div className="min-w-0">
                  <span className={WARNING_ACTIONS.has(event.action) ? "text-amber-500" : undefined}>
                    {ACTION_LABELS[event.action] ?? event.action}
                  </span>
                  {event.target && <span className="text-muted-foreground"> · {event.target}</span>}
                  {extra && <span className="text-muted-foreground"> · {extra}</span>}
                  <div className="text-xs text-muted-foreground">
                    {event.actor_email ?? "Unknown user"}
                    {event.ip_address ? ` · ${event.ip_address}` : ""}
                  </div>
                </div>
                <time className="shrink-0 text-xs text-muted-foreground">
                  {event.created_at ? new Date(event.created_at).toLocaleString() : ""}
                </time>
              </div>
            );
          })}
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            {total} events · page {page + 1} of {pages}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button size="sm" variant="outline" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
