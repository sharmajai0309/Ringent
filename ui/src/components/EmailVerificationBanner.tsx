"use client";

import { MailWarning } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  getCurrentUserApiV1AuthMeGet,
  resendVerificationApiV1AuthResendVerificationPost,
} from "@/client/sdk.gen";
import { Button } from "@/components/ui/button";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";

/** Asks local-auth users to verify their email while calls are blocked on it. */
export function EmailVerificationBanner() {
  const { user, loading: authLoading, provider } = useAuth();
  const [show, setShow] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const hasFetched = useRef(false);

  useEffect(() => {
    if (authLoading || !user || provider !== "local" || hasFetched.current) return;
    hasFetched.current = true;
    getCurrentUserApiV1AuthMeGet().then((res) => {
      if (res.data && !res.data.email_verified) {
        setEmail(res.data.email ?? null);
        setShow(res.data.email_verification_required ?? false);
      }
    });
  }, [authLoading, user, provider]);

  if (!show) return null;

  const resend = async () => {
    setSending(true);
    try {
      const res = await resendVerificationApiV1AuthResendVerificationPost();
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't send the email"));
        return;
      }
      toast.success("Verification email sent");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center justify-center gap-3 border-b border-amber-500/30 bg-amber-500/10 px-4 py-2 text-sm">
      <MailWarning className="h-4 w-4 text-amber-500" />
      <span>
        Verify {email ?? "your email"} to start making calls. Check your inbox for the link.
      </span>
      <Button size="sm" variant="outline" onClick={resend} disabled={sending}>
        {sending ? "Sending..." : "Resend email"}
      </Button>
    </div>
  );
}
