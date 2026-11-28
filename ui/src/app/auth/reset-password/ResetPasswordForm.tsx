"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { resetPasswordApiV1AuthResetPasswordPost } from "@/client/sdk.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { MfaChallenge } from "@/components/auth/MfaChallenge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";

export function ResetPasswordForm({ token }: { token: string }) {
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [mfaToken, setMfaToken] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 8) {
      toast.error("Password must be at least 8 characters");
      return;
    }
    if (password !== confirmPassword) {
      toast.error("Passwords do not match");
      return;
    }

    setLoading(true);
    try {
      const res = await resetPasswordApiV1AuthResetPasswordPost({
        body: { token, password },
      });
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Couldn't reset the password"));
        return;
      }
      if (res.data.mfa_required && res.data.mfa_token) {
        // The link proved the email; two-factor still applies.
        toast.success("Password changed. Now enter your two-factor code.");
        setMfaToken(res.data.mfa_token);
        return;
      }

      // Signed in with the new password; other sessions have ended.
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.data.token, user: res.data.user }),
      });
      toast.success("Password changed");
      window.location.href = "/after-sign-in";
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  if (mfaToken) {
    return (
      <AuthShell>
        <MfaChallenge
          mfaToken={mfaToken}
          onSignedIn={() => {
            window.location.href = "/after-sign-in";
          }}
        />
      </AuthShell>
    );
  }

  if (!token) {
    return (
      <AuthShell>
        <div className="space-y-1.5 text-center">
          <h1 className="text-2xl font-semibold tracking-tight">Link incomplete</h1>
          <p className="text-sm text-muted-foreground">
            Open the link from your email again, or ask for a new one.
          </p>
        </div>
        <Button asChild className="w-full">
          <Link href="/auth/forgot-password">Send a new link</Link>
        </Button>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Choose a new password</h1>
        <p className="text-sm text-muted-foreground">
          You&apos;ll be signed out everywhere else.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="password">New password</Label>
          <Input
            id="password"
            type="password"
            placeholder="At least 8 characters"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirmPassword">Confirm password</Label>
          <Input
            id="confirmPassword"
            type="password"
            placeholder="Confirm your password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <Button type="submit" className="w-full" disabled={loading}>
          {loading ? "Saving..." : "Save password"}
        </Button>
      </form>

      <p className="text-center text-sm text-muted-foreground">
        <Link href="/auth/forgot-password" className="text-primary underline-offset-4 hover:underline">
          Send a new link
        </Link>
      </p>
    </AuthShell>
  );
}
