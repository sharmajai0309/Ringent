"use client";

import { ArrowRight, Lock, Mail, User } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  getInviteApiV1AuthInvitesTokenGet,
  signupApiV1AuthSignupPost,
} from "@/client/sdk.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { IconInput } from "@/components/auth/IconInput";
import { OAuthButtons } from "@/components/auth/OAuthButtons";
import { Turnstile } from "@/components/auth/Turnstile";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { type AccountType } from "@/lib/account-type";
import { detailFromError } from "@/lib/apiError";

export function SignupForm({
  inviteToken,
  captchaSiteKey,
  initialType = "business",
  oauthProviders = [],
}: {
  inviteToken?: string;
  captchaSiteKey?: string | null;
  initialType?: AccountType;
  oauthProviders?: string[];
}) {
  // Only a starting point: the business step asks what they are and can change it.
  const accountType = initialType;
  // An invite already proves a human; open sign-ups need the CAPTCHA when on.
  const needsCaptcha = Boolean(captchaSiteKey) && !inviteToken;
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [invitedBy, setInvitedBy] = useState<string | null>(null);
  const inviteFetched = useRef(false);

  // An invite fixes the email: the account must match the invited address.
  useEffect(() => {
    if (!inviteToken || inviteFetched.current) return;
    inviteFetched.current = true;
    getInviteApiV1AuthInvitesTokenGet({ path: { token: inviteToken } }).then((res) => {
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "This invite is invalid or has expired."));
        return;
      }
      setEmail(res.data.email);
      setInvitedBy(res.data.invited_by ?? "A teammate");
    });
  }, [inviteToken]);
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [loading, setLoading] = useState(false);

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
      const res = await signupApiV1AuthSignupPost({
        body: {
          email,
          name: name.trim() || null,
          password,
          invite_token: inviteToken ?? null,
          captcha_token: captchaToken,
          account_type: accountType,
        },
      });

      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Signup failed"));
        return;
      }

      // Set httpOnly cookies via server route
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.data.token, user: res.data.user }),
      });

      window.location.href = "/after-sign-in";
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        {!inviteToken && (
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Step 1 of 3</p>
        )}
        <h1 className="text-2xl font-semibold tracking-tight">Create an account</h1>
        <p className="text-sm text-muted-foreground">
          {invitedBy
            ? `${invitedBy} invited you to their team`
            : "Enter your details to get started"}
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="name">Full name</Label>
          <IconInput
            icon={User}
            id="name"
            autoComplete="name"
            placeholder="Asha Rao"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="email">Email</Label>
          <IconInput
            icon={Mail}
            id="email"
            type="email"
            autoComplete="email"
            placeholder="you@example.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            readOnly={!!invitedBy}
            required
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="password">Password</Label>
          <IconInput
            icon={Lock}
            id="password"
            type="password"
            autoComplete="new-password"
            placeholder="At least 8 characters"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="confirmPassword">Confirm password</Label>
          <IconInput
            icon={Lock}
            id="confirmPassword"
            type="password"
            autoComplete="new-password"
            placeholder="Confirm your password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            required
            minLength={8}
          />
        </div>
        {needsCaptcha && captchaSiteKey && (
          <Turnstile siteKey={captchaSiteKey} onToken={setCaptchaToken} />
        )}
        <Button type="submit" className="relative h-11 w-full" disabled={loading || (needsCaptcha && !captchaToken)}>
          {loading ? "Creating account..." : "Create account"}
          {!loading && <ArrowRight className="absolute right-4 size-4" aria-hidden />}
        </Button>
      </form>

      {/* An invited person's account is created from the invite itself. */}
      <OAuthButtons accountType={inviteToken ? undefined : accountType} inviteToken={inviteToken} enabled={oauthProviders} />

      <p className="text-center text-sm text-muted-foreground">
        Already have an account?{" "}
        <Link
          href={inviteToken ? `/auth/login?invite=${encodeURIComponent(inviteToken)}` : "/auth/login"}
          className="text-cta underline-offset-4 hover:underline">
          Sign in
        </Link>
      </p>
    </AuthShell>
  );
}
