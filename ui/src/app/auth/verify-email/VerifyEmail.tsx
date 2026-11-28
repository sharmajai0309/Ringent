"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { verifyEmailApiV1AuthVerifyEmailPost } from "@/client/sdk.gen";
import { AuthShell } from "@/components/auth/AuthShell";
import { Button } from "@/components/ui/button";
import { detailFromError } from "@/lib/apiError";
import { BRAND_NAME } from "@/lib/brand";

type Status = "verifying" | "verified" | "failed";

export function VerifyEmail({ token }: { token: string }) {
  const [status, setStatus] = useState<Status>(token ? "verifying" : "failed");
  const [error, setError] = useState("This verification link is incomplete.");
  const started = useRef(false);

  useEffect(() => {
    if (!token || started.current) return;
    started.current = true;
    verifyEmailApiV1AuthVerifyEmailPost({ body: { token } })
      .then((res) => {
        if (res.error) {
          setError(detailFromError(res.error, "This verification link is invalid or has expired."));
          setStatus("failed");
        } else {
          setStatus("verified");
        }
      })
      .catch(() => {
        setError("An error occurred. Please try again.");
        setStatus("failed");
      });
  }, [token]);

  return (
    <AuthShell>
      <div className="space-y-1.5 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">
          {status === "verifying" && "Verifying your email..."}
          {status === "verified" && "Email verified"}
          {status === "failed" && "Couldn't verify your email"}
        </h1>
        <p className="text-sm text-muted-foreground">
          {status === "verified" && "You're all set to make calls."}
          {status === "failed" &&
            `${error} Sign in and use "Resend email" to get a new link.`}
        </p>
      </div>
      {status !== "verifying" && (
        <Button asChild className="w-full">
          <Link href="/after-sign-in">Continue to {BRAND_NAME}</Link>
        </Button>
      )}
    </AuthShell>
  );
}
