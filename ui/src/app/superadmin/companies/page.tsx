"use client";

import { ArrowLeft, Ban, CheckCircle, ChevronLeft, ChevronRight, Loader2, Lock, LockOpen, RefreshCw, RotateCcw, ShieldOff } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { toast } from "sonner";

import {
  changeOrganizationAccountTypeApiV1SuperuserOrganizationsOrganizationIdAccountTypePost,
  changeOrganizationStatusApiV1SuperuserOrganizationsOrganizationIdStatusPost,
  listOrganizationsApiV1SuperuserOrganizationsGet,
} from "@/client/sdk.gen";
import type {
  SuperuserOrganizationResponse,
  SuperuserOrganizationsListResponse,
} from "@/client/types.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { formatDateTime } from "@/lib/dateTime";

type Status = SuperuserOrganizationResponse["status"];
type Action = "approve" | "reject" | "suspend" | "restore";
type AccountType = SuperuserOrganizationResponse["account_type"];

const ACCOUNT_TYPES: { value: AccountType; label: string }[] = [
  { value: "business", label: "Business" },
  { value: "developer", label: "Developer" },
  { value: "enterprise", label: "Enterprise" },
];

const FILTERS: { value: Status | "all"; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "approved", label: "Approved" },
  { value: "suspended", label: "Suspended" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

const STATUS_BADGE: Record<Status, string> = {
  pending: "border-amber-500/40 bg-amber-500/10 text-amber-600 dark:text-amber-400",
  approved: "border-emerald-500/40 bg-emerald-500/10 text-emerald-600 dark:text-emerald-400",
  rejected: "border-border bg-muted text-muted-foreground",
  suspended: "border-red-500/40 bg-red-500/10 text-red-600 dark:text-red-400",
};

const ACTIONS: Record<
  Action,
  { target: "approved" | "rejected" | "suspended"; label: string; title: string; description: string; askReason: boolean }
> = {
  approve: {
    target: "approved",
    label: "Approve",
    title: "Approve this company?",
    description: "Its team can start using Ringent straight away. The owner gets an email.",
    askReason: false,
  },
  reject: {
    target: "rejected",
    label: "Reject",
    title: "Reject this company?",
    description: "Its team stays blocked. The owner gets an email with the reason you give.",
    askReason: true,
  },
  suspend: {
    target: "suspended",
    label: "Suspend",
    title: "Suspend this company?",
    description:
      "Every member is blocked at once and new calls, campaigns and API requests stop until you restore it. The owner gets an email.",
    askReason: true,
  },
  restore: {
    target: "approved",
    label: "Restore",
    title: "Restore this company?",
    description: "Its team can sign in and make calls again. The owner gets an email.",
    askReason: false,
  },
};

function actionsFor(status: Status): Action[] {
  switch (status) {
    case "pending":
      return ["approve", "reject"];
    case "approved":
      return ["suspend"];
    case "suspended":
      return ["restore"];
    case "rejected":
      return ["approve"];
  }
}

export default function CompaniesPage() {
  const { user, loading: authLoading } = useAuth();
  const [filter, setFilter] = useState<Status | "all">("pending");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<SuperuserOrganizationsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState<{ organization: SuperuserOrganizationResponse; action: Action } | null>(null);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    const res = await listOrganizationsApiV1SuperuserOrganizationsGet({
      query: { status: filter === "all" ? undefined : filter, page, limit: 50 },
    });
    if (res.error) {
      setError(detailFromError(res.error, "Couldn't load companies"));
    } else if (res.data) {
      setError(null);
      setData(res.data);
    }
    setLoading(false);
  }, [filter, page]);

  useEffect(() => {
    if (authLoading || !user) return;
    void load();
  }, [authLoading, user, load]);

  const confirm = async () => {
    if (!pending) return;
    const spec = ACTIONS[pending.action];
    setSaving(true);
    try {
      const res = await changeOrganizationStatusApiV1SuperuserOrganizationsOrganizationIdStatusPost({
        path: { organization_id: pending.organization.id },
        body: { status: spec.target, reason: reason.trim() || null },
      });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't change the status"));
        return;
      }
      toast.success(`${pending.organization.owner_email ?? `Company ${pending.organization.id}`}: ${res.data?.status}`);
      setPending(null);
      setReason("");
      await load();
    } finally {
      setSaving(false);
    }
  };

  // Set a company's account type and/or lock it so its members cannot switch it.
  const updateAccountType = async (
    organization: SuperuserOrganizationResponse,
    change: { account_type?: AccountType; locked?: boolean },
  ) => {
    const res = await changeOrganizationAccountTypeApiV1SuperuserOrganizationsOrganizationIdAccountTypePost({
      path: { organization_id: organization.id },
      body: change,
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't change the account type"));
      return;
    }
    toast.success(`Company ${organization.id}: ${res.data?.account_type}${res.data?.account_type_locked ? " (locked)" : ""}`);
    await load();
  };

  const counts = data?.status_counts ?? {};
  const allCount = Object.values(counts).reduce((sum, n) => sum + n, 0);

  return (
    <main className="container mx-auto space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link href="/superadmin" className="mb-2 inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="mr-1 h-4 w-4" />
            Super Admin
          </Link>
          <h1 className="text-2xl font-bold">Companies</h1>
          <p className="text-sm text-muted-foreground">Approve new sign-ups, and suspend or restore companies.</p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
          <RefreshCw className={`mr-2 h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </Button>
      </div>

      {data && !data.approval_required && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm">
          New sign-ups are approved automatically. Set <code>REQUIRE_ORGANIZATION_APPROVAL=true</code> in the
          server&apos;s .env to review them here first.
        </div>
      )}

      <Tabs
        value={filter}
        onValueChange={(value) => {
          setFilter(value as Status | "all");
          setPage(1);
        }}
      >
        <TabsList>
          {FILTERS.map((f) => (
            <TabsTrigger key={f.value} value={f.value}>
              {f.label}
              <span className="ml-1.5 text-xs text-muted-foreground">
                {f.value === "all" ? allCount : (counts[f.value] ?? 0)}
              </span>
            </TabsTrigger>
          ))}
        </TabsList>
      </Tabs>

      <Card>
        <CardHeader>
          <CardTitle>{FILTERS.find((f) => f.value === filter)?.label} companies</CardTitle>
          <CardDescription>{data ? `${data.total_count} total` : "Loading..."}</CardDescription>
        </CardHeader>
        <CardContent>
          {error && (
            <div className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-600 dark:text-red-400">
              {error}
            </div>
          )}
          {loading && !data ? (
            <div className="flex justify-center py-12">
              <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
            </div>
          ) : data && data.organizations.length === 0 ? (
            <p className="py-12 text-center text-sm text-muted-foreground">No companies here.</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>ID</TableHead>
                    <TableHead>Company</TableHead>
                    <TableHead>Owner</TableHead>
                    <TableHead>Members</TableHead>
                    <TableHead>Signed up</TableHead>
                    <TableHead>Account type</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data?.organizations.map((organization) => (
                    <TableRow key={organization.id}>
                      <TableCell className="font-mono text-xs">{organization.id}</TableCell>
                      <TableCell>
                        {organization.company_name ?? <span className="text-muted-foreground">Not filled in</span>}
                        {(organization.business_type || organization.monthly_calls) && (
                          <p className="text-xs text-muted-foreground">
                            {[organization.business_type?.replace("_", " "), organization.monthly_calls?.replaceAll("_", " ")]
                              .filter(Boolean)
                              .join(" · ")}
                          </p>
                        )}
                      </TableCell>
                      <TableCell>
                        {organization.owner_email ?? <span className="text-muted-foreground">No owner</span>}
                        {organization.owner_phone && (
                          <p className="text-xs text-muted-foreground">{organization.owner_phone}</p>
                        )}
                      </TableCell>
                      <TableCell>{organization.member_count}</TableCell>
                      <TableCell className="whitespace-nowrap text-sm">
                        {organization.created_at ? formatDateTime(organization.created_at) : "-"}
                      </TableCell>
                      <TableCell>
                        <div className="flex items-center gap-2">
                          <Select
                            value={organization.account_type}
                            onValueChange={(value) => void updateAccountType(organization, { account_type: value as AccountType })}
                          >
                            <SelectTrigger className="h-8 w-[8.5rem]" aria-label={`Account type of company ${organization.id}`}>
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {ACCOUNT_TYPES.map((type) => (
                                <SelectItem key={type.value} value={type.value}>
                                  {type.label}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                          <Button
                            size="icon"
                            variant="outline"
                            className="h-8 w-8"
                            title={organization.account_type_locked ? "Locked: the company cannot switch. Click to unlock." : "Unlocked: the company can switch. Click to lock."}
                            onClick={() => void updateAccountType(organization, { locked: !organization.account_type_locked })}
                          >
                            {organization.account_type_locked ? <Lock className="h-4 w-4" /> : <LockOpen className="h-4 w-4" />}
                            <span className="sr-only">
                              {organization.account_type_locked ? "Unlock account type" : "Lock account type"}
                            </span>
                          </Button>
                        </div>
                      </TableCell>
                      <TableCell>
                        <Badge variant="outline" className={STATUS_BADGE[organization.status]}>
                          {organization.status}
                        </Badge>
                        {organization.status_reason && (
                          <p className="mt-1 max-w-[16rem] text-xs text-muted-foreground">{organization.status_reason}</p>
                        )}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex justify-end gap-2">
                          {actionsFor(organization.status).map((action) => (
                            <Button
                              key={action}
                              size="sm"
                              variant={action === "approve" || action === "restore" ? "default" : "outline"}
                              onClick={() => {
                                setReason("");
                                setPending({ organization, action });
                              }}
                            >
                              {action === "approve" && <CheckCircle className="mr-1.5 h-4 w-4" />}
                              {action === "restore" && <RotateCcw className="mr-1.5 h-4 w-4" />}
                              {action === "reject" && <Ban className="mr-1.5 h-4 w-4" />}
                              {action === "suspend" && <ShieldOff className="mr-1.5 h-4 w-4" />}
                              {ACTIONS[action].label}
                            </Button>
                          ))}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}

          {data && data.total_pages > 1 && (
            <div className="mt-4 flex items-center justify-end gap-2 text-sm">
              <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <span>
                Page {data.page} of {data.total_pages}
              </span>
              <Button
                variant="outline"
                size="sm"
                disabled={page >= data.total_pages}
                onClick={() => setPage((p) => p + 1)}
              >
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Dialog open={pending !== null} onOpenChange={(open) => !open && !saving && setPending(null)}>
        <DialogContent>
          {pending && (
            <>
              <DialogHeader>
                <DialogTitle>{ACTIONS[pending.action].title}</DialogTitle>
                <DialogDescription>
                  {pending.organization.owner_email ?? `Company ${pending.organization.id}`}.{" "}
                  {ACTIONS[pending.action].description}
                </DialogDescription>
              </DialogHeader>
              {ACTIONS[pending.action].askReason && (
                <div className="space-y-2">
                  <Label htmlFor="status-reason">Reason (shown to the owner)</Label>
                  <Textarea
                    id="status-reason"
                    value={reason}
                    maxLength={500}
                    onChange={(e) => setReason(e.target.value)}
                    placeholder="Optional"
                  />
                </div>
              )}
              <DialogFooter>
                <Button variant="outline" onClick={() => setPending(null)} disabled={saving}>
                  Cancel
                </Button>
                <Button
                  variant={pending.action === "suspend" || pending.action === "reject" ? "destructive" : "default"}
                  onClick={() => void confirm()}
                  disabled={saving}
                >
                  {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  {ACTIONS[pending.action].label}
                </Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </main>
  );
}
