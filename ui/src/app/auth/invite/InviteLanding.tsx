"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { getInviteApiV1AuthInvitesTokenGet } from "@/client/sdk.gen";
import type { InviteDetailsResponse } from "@/client/types.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { Button } from "@/components/ui/button";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { acceptInvite } from "@/lib/auth/invite";
import { BRAND_NAME } from "@/lib/brand";

export function InviteLanding({ token }: { token: string }) {
  const { user, loading: authLoading, getAccessToken, logout } = useAuth();
  const [invite, setInvite] = useState<InviteDetailsResponse | null>(null);
  const [error, setError] = useState<string | null>(token ? null : "This invite link is incomplete.");
  const [accepting, setAccepting] = useState(false);
  const fetched = useRef(false);

  useEffect(() => {
    if (!token || fetched.current) return;
    fetched.current = true;
    getInviteApiV1AuthInvitesTokenGet({ path: { token } })
      .then((res) => {
        if (res.error || !res.data) {
          setError(detailFromError(res.error, "This invite is invalid or has expired."));
        } else {
          setInvite(res.data);
        }
      })
      .catch(() => setError("An error occurred. Please try again."));
  }, [token]);

  const handleAccept = async () => {
    setAccepting(true);
    try {
      const message = await acceptInvite(token, await getAccessToken());
      if (message) {
        setError(message);
        return;
      }
      window.location.href = "/after-sign-in";
    } catch {
      setError("An error occurred. Please try again.");
    } finally {
      setAccepting(false);
    }
  };

  const query = `invite=${encodeURIComponent(token)}`;
  const inviter = invite?.invited_by ?? "A teammate";

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">
          {error ? "Invite unavailable" : `Join a team on ${BRAND_NAME}`}
        </h1>
        <p className="text-sm text-muted-foreground">
          {error ?? (invite ? `${inviter} invited ${invite.email} to their team.` : "Loading invite...")}
        </p>
      </div>

      {invite && !authLoading && (
        <div className="space-y-3">
          {user ? (
            <>
              <Button className="w-full" onClick={handleAccept} disabled={accepting}>
                {accepting ? "Joining..." : "Join team"}
              </Button>
              {error && (
                <Button variant="outline" className="w-full" onClick={logout}>
                  Sign out and use another account
                </Button>
              )}
            </>
          ) : invite.account_exists ? (
            <Button asChild className="w-full">
              <Link href={`/auth/login?${query}`}>Sign in to accept</Link>
            </Button>
          ) : (
            <Button asChild className="w-full">
              <Link href={`/auth/signup?${query}`}>Create your account</Link>
            </Button>
          )}
        </div>
      )}
    </AuthShell>
  );
}
