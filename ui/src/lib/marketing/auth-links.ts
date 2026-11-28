import "server-only";

import { cookies } from "next/headers";

import { getAuthProvider, getSignupEnabled } from "@/lib/auth/config";
import { OSS_TOKEN_COOKIE } from "@/lib/auth/cookies";

export interface MarketingAuth {
  /** Where "Sign in" goes. */
  signInHref: string;
  /** Where the primary "Start building" call to action goes. */
  startHref: string;
  /** True when the visitor already has a session (self-hosted/local auth only). */
  signedIn: boolean;
}

/**
 * Resolve the account links for the marketing pages from the backend's auth
 * setup, so they point at the real flow for this deployment:
 *
 * - local auth: /auth/signup (or /auth/login when sign-ups are disabled)
 * - Stack auth: its hosted handler routes
 *
 * `getAuthProvider` / `getSignupEnabled` fall back to local auth with sign-ups
 * enabled when the backend can't be reached, so the marketing pages still render
 * with working links.
 *
 * Session detection only covers local auth (a cookie read). With Stack the
 * visitor always sees Sign in / Start building, and Stack's own pages forward a
 * signed-in user onwards.
 */
export async function getMarketingAuth(): Promise<MarketingAuth> {
  const [provider, signupEnabled] = await Promise.all([
    getAuthProvider(),
    getSignupEnabled(),
  ]);

  if (provider === "stack") {
    return {
      signInHref: "/handler/sign-in",
      startHref: signupEnabled ? "/handler/sign-up" : "/handler/sign-in",
      signedIn: false,
    };
  }

  const cookieStore = await cookies();
  const signedIn = Boolean(cookieStore.get(OSS_TOKEN_COOKIE)?.value);
  return {
    signInHref: "/auth/login",
    startHref: signedIn ? "/" : signupEnabled ? "/auth/signup" : "/auth/login",
    signedIn,
  };
}
