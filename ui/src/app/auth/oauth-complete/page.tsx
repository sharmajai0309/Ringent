"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { AuthShell } from "@/components/auth/AuthShell";
import { MfaChallenge } from "@/components/auth/MfaChallenge";
import { Button } from "@/components/ui/button";

/**
 * Where the backend sends the browser after Google/GitHub sign-in. The result is in the URL
 * fragment (never sent to a server): a session to store as our cookie, a two-factor challenge,
 * or an error message.
 */
export default function OAuthCompletePage() {
  const [error, setError] = useState<string | null>(null);
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const handled = useRef(false);

  const finish = async (token: string, user: unknown) => {
    await fetch("/api/auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token, user }),
    });
    window.location.href = "/after-sign-in";
  };

  useEffect(() => {
    if (handled.current) return;
    handled.current = true;
    const params = new URLSearchParams(window.location.hash.slice(1));
    // Take the result out of the address bar and the history right away.
    window.history.replaceState(null, "", window.location.pathname);
    const failure = params.get("error");
    const mfa = params.get("mfa_token");
    const token = params.get("token");
    if (failure) {
      setError(failure);
    } else if (mfa) {
      setMfaToken(mfa);
    } else if (token) {
      let user: unknown = null;
      try {
        user = JSON.parse(params.get("user") ?? "null");
      } catch {
        // The session cookie only needs the token; the app reloads the user.
      }
      void finish(token, user);
    } else {
      setError("Sign-in did not complete. Please try again.");
    }
  }, []);

  if (mfaToken) {
    return (
      <AuthShell>
        <MfaChallenge mfaToken={mfaToken} onSignedIn={() => {
            // MfaChallenge has already stored the session.
            window.location.href = "/after-sign-in";
          }} />
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <div className="space-y-4 text-center">
        <h1 className="text-2xl font-semibold tracking-tight">
          {error ? "Couldn't sign you in" : "Signing you in..."}
        </h1>
        {error && (
          <>
            <p className="text-sm text-muted-foreground">{error}</p>
            <Button asChild className="w-full">
              <Link href="/auth/login">Back to sign in</Link>
            </Button>
          </>
        )}
      </div>
    </AuthShell>
  );
}
