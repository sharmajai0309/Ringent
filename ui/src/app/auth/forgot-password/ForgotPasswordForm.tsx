"use client";

import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { forgotPasswordApiV1AuthForgotPasswordPost } from "@/client/sdk.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { Turnstile } from "@/components/auth/Turnstile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";

export function ForgotPasswordForm({ captchaSiteKey }: { captchaSiteKey?: string | null }) {
  const [captchaToken, setCaptchaToken] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await forgotPasswordApiV1AuthForgotPasswordPost({
        body: { email, captcha_token: captchaToken },
      });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't send the reset link"));
        return;
      }
      setSent(true);
    } catch {
      toast.error("An error occurred. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">Reset your password</h1>
        <p className="text-sm text-muted-foreground">
          {sent
            ? "If an account exists for this email, a reset link is on its way. It works for one hour."
            : "Enter your email and we'll send you a link to choose a new password"}
        </p>
      </div>

      {!sent && (
        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-2">
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              type="email"
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
          </div>
          {captchaSiteKey && <Turnstile siteKey={captchaSiteKey} onToken={setCaptchaToken} />}
          <Button
            type="submit"
            className="w-full"
            disabled={loading || (Boolean(captchaSiteKey) && !captchaToken)}
          >
            {loading ? "Sending..." : "Send reset link"}
          </Button>
        </form>
      )}

      <p className="text-center text-sm text-muted-foreground">
        <Link href="/auth/login" className="text-primary underline-offset-4 hover:underline">
          Back to sign in
        </Link>
      </p>
    </AuthShell>
  );
}
