"use client";

import { useState } from "react";
import { toast } from "sonner";

import { verifyMfaApiV1AuthMfaVerifyPost } from "@/client/sdk.gen";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";

/**
 * Second sign-in step for accounts with two-factor on. Takes the challenge
 * token from /auth/login (or /auth/reset-password), and on success stores the
 * session and calls ``onSignedIn`` with the session token.
 */
export function MfaChallenge({
  mfaToken,
  onSignedIn,
}: {
  mfaToken: string;
  onSignedIn: (sessionToken: string) => Promise<void> | void;
}) {
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  const [loading, setLoading] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await verifyMfaApiV1AuthMfaVerifyPost({ body: { mfa_token: mfaToken, code } });
      if (res.error || !res.data?.token) {
        toast.error(detailFromError(res.error, "That code isn't right"));
        return;
      }
      await fetch("/api/auth/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: res.data.token, user: res.data.user }),
      });
      await onSignedIn(res.data.token);
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Two-factor authentication</h1>
        <p className="text-sm text-muted-foreground">
          {useRecovery
            ? "Enter one of the recovery codes you saved when you turned on two-factor."
            : "Enter the 6-digit code from your authenticator app."}
        </p>
      </div>
      <div className="space-y-2">
        <Label htmlFor="mfa-code">{useRecovery ? "Recovery code" : "Code"}</Label>
        <Input
          id="mfa-code"
          value={code}
          onChange={(e) => setCode(e.target.value)}
          inputMode={useRecovery ? "text" : "numeric"}
          autoComplete="one-time-code"
          placeholder={useRecovery ? "abcde-12345" : "123456"}
          autoFocus
          required
        />
      </div>
      <Button type="submit" className="w-full" disabled={loading || !code.trim()}>
        {loading ? "Verifying..." : "Verify"}
      </Button>
      <button
        type="button"
        className="w-full text-center text-sm text-muted-foreground underline-offset-4 hover:underline"
        onClick={() => {
          setUseRecovery(!useRecovery);
          setCode("");
        }}
      >
        {useRecovery ? "Use your authenticator app instead" : "Lost your phone? Use a recovery code"}
      </button>
    </form>
  );
}
