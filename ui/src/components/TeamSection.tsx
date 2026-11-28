"use client";

import { Crown, LogOut, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  changeMemberRecordScopeApiV1OrganizationsTeamMembersUserIdRecordScopePut,
  changeMemberRoleApiV1OrganizationsTeamMembersUserIdPatch,
  getTeamApiV1OrganizationsTeamGet,
  inviteMemberApiV1OrganizationsTeamInvitesPost,
  inviteMembersApiV1OrganizationsTeamInvitesBulkPost,
  leaveTeamApiV1OrganizationsTeamLeavePost,
  listMembershipsApiV1OrganizationsMembershipsGet,
  removeMemberApiV1OrganizationsTeamMembersUserIdDelete,
  revokeInviteApiV1OrganizationsTeamInvitesInviteIdDelete,
  switchOrganizationApiV1OrganizationsMembershipsSwitchPost,
} from "@/client/sdk.gen";
import type {
  OrganizationMembershipResponse,
  TeamMemberResponse,
  TeamResponse,
} from "@/client/types.gen";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";

type Role = TeamMemberResponse["role"];

const ROLE_LABELS: Record<Role, string> = {
  owner: "Owner",
  admin: "Admin",
  manager: "Manager",
  developer: "Developer",
  supervisor: "Supervisor",
  sales: "Sales",
  front_desk: "Front desk",
  staff: "Staff",
  trainer: "Trainer",
  viewer: "Viewer",
};

const ROLE_DESCRIPTIONS: Record<Exclude<Role, "owner">, string> = {
  admin: "Everything except ownership: team, numbers, settings, billing, API keys.",
  manager: "Runs the business side: all CRM records, assignments, staff and shifts, knowledge.",
  developer: "Builds and tests agents, tools, knowledge base, models and API keys.",
  supervisor: "Runs campaigns, the do-not-call list and calling hours; sees calls and recordings.",
  sales: "Works the leads assigned to them: updates, notes, tasks, bookings.",
  front_desk: "Takes enquiries and books appointments for everyone; no payment details.",
  staff: "Sees the customers and sessions assigned to them and records outcomes.",
  trainer: "Gym trainer: only their own members and sessions; no payments, billing or settings.",
  viewer: "Read-only: agents, calls, campaigns and reports.",
};

// Roles an admin can give; only the owner manages admins and ownership.
const ADMIN_ASSIGNABLE: Role[] = ["manager", "developer", "supervisor", "sales", "front_desk", "staff", "trainer", "viewer"];
const OWNER_ASSIGNABLE: Role[] = ["admin", ...ADMIN_ASSIGNABLE];
// Splits a pasted list of addresses on commas, spaces and new lines.
const parseEmails = (text: string) =>
  Array.from(new Set(text.split(/[\s,;]+/).map((e) => e.trim().toLowerCase()).filter(Boolean)));

type PendingAction =
  | { kind: "remove"; member: TeamMemberResponse }
  | { kind: "transfer"; member: TeamMemberResponse }
  | { kind: "leave" };

export function TeamSection() {
  const { user, loading: authLoading } = useAuth();
  const [team, setTeam] = useState<TeamResponse | null>(null);
  const [memberships, setMemberships] = useState<OrganizationMembershipResponse[]>([]);
  const [email, setEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<Role>("viewer");
  const [inviting, setInviting] = useState(false);
  const [pending, setPending] = useState<PendingAction | null>(null);
  const hasFetched = useRef(false);

  const load = useCallback(async () => {
    const [teamRes, membershipsRes] = await Promise.all([
      getTeamApiV1OrganizationsTeamGet(),
      listMembershipsApiV1OrganizationsMembershipsGet(),
    ]);
    if (teamRes.error) {
      toast.error(detailFromError(teamRes.error, "Couldn't load your team"));
    } else if (teamRes.data) {
      setTeam(teamRes.data);
    }
    if (membershipsRes.data) setMemberships(membershipsRes.data);
  }, []);

  useEffect(() => {
    if (authLoading || !user || hasFetched.current) return;
    hasFetched.current = true;
    load();
  }, [authLoading, user, load]);

  if (!team) {
    return <p className="text-sm text-muted-foreground">Loading team...</p>;
  }

  const yourRole = team.your_role;
  const isOwner = yourRole === "owner";
  const canManage = yourRole === "owner" || yourRole === "admin";
  const assignable = isOwner ? OWNER_ASSIGNABLE : canManage ? ADMIN_ASSIGNABLE : [];
  const canManageMember = (member: TeamMemberResponse) =>
    !member.is_you && member.role !== "owner" && assignable.includes(member.role);

  const invite = async (e: React.FormEvent) => {
    e.preventDefault();
    const emails = parseEmails(email);
    setInviting(true);
    try {
      if (emails.length > 1) {
        const res = await inviteMembersApiV1OrganizationsTeamInvitesBulkPost({
          body: { emails, role: inviteRole as Exclude<Role, "owner"> },
        });
        if (res.error || !res.data) {
          toast.error(detailFromError(res.error, "Couldn't send the invites"));
          return;
        }
        if (res.data.sent.length) toast.success(`${res.data.sent.length} invite${res.data.sent.length === 1 ? "" : "s"} sent`);
        for (const failure of res.data.failed) toast.error(`${failure.email}: ${failure.error}`);
        setEmail(res.data.failed.map((f) => f.email).join(", "));
        await load();
        return;
      }
      const res = await inviteMemberApiV1OrganizationsTeamInvitesPost({
        body: { email: emails[0] ?? email, role: inviteRole as Exclude<Role, "owner"> },
      });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't send the invite"));
        return;
      }
      toast.success(`Invite sent to ${email}`);
      setEmail("");
      setInviteRole("viewer");
      await load();
    } finally {
      setInviting(false);
    }
  };

  const revoke = async (inviteId: number) => {
    const res = await revokeInviteApiV1OrganizationsTeamInvitesInviteIdDelete({
      path: { invite_id: inviteId },
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't cancel the invite"));
      return;
    }
    await load();
  };

  const changeRole = async (member: TeamMemberResponse, role: Role) => {
    const res = await changeMemberRoleApiV1OrganizationsTeamMembersUserIdPatch({
      path: { user_id: member.id },
      body: { role },
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't change the role"));
      return false;
    }
    return true;
  };

  const changeScope = async (member: TeamMemberResponse, scope: string) => {
    const res = await changeMemberRecordScopeApiV1OrganizationsTeamMembersUserIdRecordScopePut({
      path: { user_id: member.id },
      body: { record_scope: scope === "default" ? null : (scope as "all" | "assigned") },
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't change what they see"));
      return;
    }
    toast.success("Saved");
    await load();
  };

  const confirm = async () => {
    const action = pending;
    setPending(null);
    if (!action) return;

    if (action.kind === "remove") {
      const res = await removeMemberApiV1OrganizationsTeamMembersUserIdDelete({
        path: { user_id: action.member.id },
      });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't remove the member"));
        return;
      }
      toast.success("Member removed");
      await load();
    } else if (action.kind === "transfer") {
      if (await changeRole(action.member, "owner")) {
        toast.success(`${action.member.email ?? "They"} now own the team`);
        await load();
      }
    } else {
      const res = await leaveTeamApiV1OrganizationsTeamLeavePost();
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't leave the team"));
        return;
      }
      window.location.href = "/after-sign-in";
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

  const dialogCopy = (() => {
    if (!pending) return null;
    if (pending.kind === "remove") {
      return {
        title: "Remove member?",
        description: `${pending.member.email ?? "This member"} loses access to this workspace.`,
        action: "Remove",
      };
    }
    if (pending.kind === "transfer") {
      return {
        title: "Make owner?",
        description: `${pending.member.email ?? "This member"} becomes the owner and you become an admin. Only they can undo this.`,
        action: "Make owner",
      };
    }
    return {
      title: "Leave team?",
      description: "You lose access to this workspace until someone invites you again.",
      action: "Leave team",
    };
  })();

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        {team.members.map((member) => (
          <div
            key={member.id}
            className="flex flex-wrap items-center justify-between gap-3 rounded-md border px-3 py-2"
          >
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-sm">{member.email ?? `User ${member.id}`}</span>
              {member.is_you && <Badge variant="secondary">You</Badge>}
              {!member.email_verified && <Badge variant="outline">Unverified</Badge>}
              {member.record_scope === "assigned" && (
                <Badge variant="outline" title="Sees only CRM records assigned to them">Assigned records only</Badge>
              )}
            </div>
            <div className="flex items-center gap-1">
              {canManageMember(member) ? (
                <>
                  <Select
                    value={member.role}
                    onValueChange={async (role) => {
                      if (await changeRole(member, role as Role)) {
                        toast.success(`${member.email ?? "Member"} is now ${ROLE_LABELS[role as Role].toLowerCase()}`);
                        await load();
                      }
                    }}
                  >
                    <SelectTrigger className="h-8 w-36" aria-label={`Role of ${member.email ?? "member"}`}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {assignable.map((role) => (
                        <SelectItem key={role} value={role}>
                          {ROLE_LABELS[role]}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  {member.role !== "admin" && (
                    <Select
                      value={member.record_scope_is_default ? "default" : member.record_scope}
                      onValueChange={(scope) => changeScope(member, scope)}
                    >
                      <SelectTrigger className="h-8 w-40" aria-label={`CRM records ${member.email ?? "member"} sees`}>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="default">Role default</SelectItem>
                        <SelectItem value="all">All records</SelectItem>
                        <SelectItem value="assigned">Assigned only</SelectItem>
                      </SelectContent>
                    </Select>
                  )}
                  {isOwner && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setPending({ kind: "transfer", member })}
                      aria-label={`Make ${member.email ?? "member"} the owner`}
                      title="Make owner"
                    >
                      <Crown className="h-4 w-4" />
                    </Button>
                  )}
                </>
              ) : (
                <Badge variant={member.role === "owner" ? "default" : "outline"}>
                  {ROLE_LABELS[member.role]}
                </Badge>
              )}
              {canManageMember(member) && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setPending({ kind: "remove", member })}
                  aria-label={`Remove ${member.email ?? "member"}`}
                >
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
          </div>
        ))}
        {team.invites.map((pendingInvite) => (
          <div
            key={pendingInvite.id}
            className="flex items-center justify-between gap-3 rounded-md border border-dashed px-3 py-2"
          >
            <div className="flex min-w-0 items-center gap-2">
              <span className="truncate text-sm text-muted-foreground">{pendingInvite.email}</span>
              <Badge variant="outline">Invited · {ROLE_LABELS[pendingInvite.role]}</Badge>
            </div>
            <Button size="sm" variant="ghost" onClick={() => revoke(pendingInvite.id)}>
              Cancel invite
            </Button>
          </div>
        ))}
      </div>

      {canManage ? (
        <form onSubmit={invite} className="space-y-2">
          <Label htmlFor="invite-email">Invite teammates</Label>
          <p className="text-xs text-muted-foreground">One address, or several separated by commas (up to 50).</p>
          <div className="flex flex-wrap gap-2">
            <Input
              id="invite-email"
              type="text"
              inputMode="email"
              autoComplete="off"
              placeholder="teammate@company.com, another@company.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              className="min-w-48 flex-1"
            />
            <Select value={inviteRole} onValueChange={(v) => setInviteRole(v as Role)}>
              <SelectTrigger className="w-36" aria-label="Invite as">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {assignable.map((role) => (
                  <SelectItem key={role} value={role}>
                    {ROLE_LABELS[role]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button type="submit" disabled={inviting}>
              {inviting ? "Sending..." : "Send invite"}
            </Button>
          </div>
          <ul className="space-y-1 text-sm text-muted-foreground">
            <li>
              <span className="font-medium text-foreground">Owner</span> — everything, including billing and handing over ownership.
            </li>
            {(Object.keys(ROLE_DESCRIPTIONS) as Exclude<Role, "owner">[]).map((role) => (
              <li key={role}>
                <span className="font-medium text-foreground">{ROLE_LABELS[role]}</span> — {ROLE_DESCRIPTIONS[role]}
              </li>
            ))}
          </ul>
        </form>
      ) : (
        <p className="text-sm text-muted-foreground">
          You&apos;re a {ROLE_LABELS[yourRole].toLowerCase()} on this team. Ask the owner or an admin to invite or remove people.
        </p>
      )}

      {!isOwner && (
        <Button variant="outline" size="sm" onClick={() => setPending({ kind: "leave" })}>
          <LogOut className="h-4 w-4" /> Leave team
        </Button>
      )}

      {memberships.length > 1 && (
        <div className="space-y-2">
          <Label>Your teams</Label>
          {memberships.map((membership) => (
            <div key={membership.id} className="flex items-center justify-between gap-3 rounded-md border px-3 py-2">
              <span className="truncate text-sm">
                {membership.label}{" "}
                <span className="text-muted-foreground">
                  ({ROLE_LABELS[membership.your_role]} · {membership.member_count}{" "}
                  {membership.member_count === 1 ? "member" : "members"})
                </span>
              </span>
              {membership.selected ? (
                <Badge variant="secondary">Current</Badge>
              ) : (
                <Button size="sm" variant="outline" onClick={() => switchTo(membership.id)}>
                  Switch
                </Button>
              )}
            </div>
          ))}
        </div>
      )}

      <AlertDialog open={pending !== null} onOpenChange={(open) => !open && setPending(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{dialogCopy?.title}</AlertDialogTitle>
            <AlertDialogDescription>{dialogCopy?.description}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={confirm}>{dialogCopy?.action}</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
