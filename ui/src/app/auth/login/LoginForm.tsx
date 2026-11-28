"use client";

import { ArrowRight, Lock, Mail } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { loginApiV1AuthLoginPost } from "@/client/sdk.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { IconInput } from "@/components/auth/IconInput";
import { MfaChallenge } from "@/components/auth/MfaChallenge";
import { OAuthButtons } from "@/components/auth/OAuthButtons";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";
import { acceptInvite } from "@/lib/auth/invite";

export function LoginForm({
  signupEnabled,
  inviteToken,
  oauthProviders = [],
}: {
  signupEnabled: boolean;
  inviteToken?: string;
  oauthProviders?: string[];
}) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [mfaToken, setMfaToken] = useState<string | null>(null);

  const finishSignIn = async (sessionToken: string) => {
    if (inviteToken) {
      const inviteError = await acceptInvite(inviteToken, sessionToken);
      if (inviteError) toast.error(inviteError);
    }
    window.location.href = "/after-sign-in";
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);

    try {
      const res = await loginApiV1AuthLoginPost({
        body: { email, password },
      });

      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Login failed"));
        return;
      }

      if (res.data.mfa_required && res.data.mfa_token) {
        setMfaToken(res.data.mfa_token);
        return;
      }
      if (!res.data.token) {
        toast.error("Login failed");
        return;
      }

      // Set httpOnly cookies via server route
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.data.token, user: res.data.user }),
      });

      await finishSignIn(res.data.token);
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  if (mfaToken) {
    return (
      <AuthShell>
        <MfaChallenge mfaToken={mfaToken} onSignedIn={finishSignIn} />
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Sign in</h1>
        <p className="text-sm text-muted-foreground">
          Enter your email and password to continue
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <IconInput
            icon={Mail}
            id="email"
            type="email"
            placeholder="you@example.com"
            autoComplete="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
        </div>
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <Label htmlFor="password">Password</Label>
            <Link
              href="/auth/forgot-password"
              className="text-sm text-cta underline-offset-4 hover:underline"
            >
              Forgot password?
            </Link>
          </div>
          <IconInput
            icon={Lock}
            id="password"
            type="password"
            placeholder="Enter your password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <Button type="submit" className="relative h-11 w-full" disabled={loading}>
          {loading ? "Signing in..." : "Sign in"}
          {!loading && <ArrowRight className="absolute right-4 size-4" aria-hidden />}
        </Button>
      </form>

      <OAuthButtons inviteToken={inviteToken} enabled={oauthProviders} />

      {(signupEnabled || inviteToken) && (
        <p className="text-center text-sm text-muted-foreground">
          Don&apos;t have an account?{" "}
          <Link
            href={inviteToken ? `/auth/signup?invite=${encodeURIComponent(inviteToken)}` : "/auth/signup"}
            className="text-cta underline-offset-4 hover:underline">
            Sign up
          </Link>
        </p>
      )}
    </AuthShell>
  );
}
