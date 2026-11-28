import { getOAuthProviders, getSignupEnabled } from "@/lib/auth/config";

import { LoginForm } from "./LoginForm";

// Resolve the backend health check before rendering so the "Sign up" link is
// correct on first paint — no client-side fetch, no flicker on locked-down
// installs. force-dynamic keeps the page off the build-time prerender, which
// would bake in the flag's build-environment value.
export const dynamic = "force-dynamic";

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ invite?: string }>;
}) {
  const [signupEnabled, oauthProviders, { invite }] = await Promise.all([
    getSignupEnabled(),
    getOAuthProviders(),
    searchParams,
  ]);
  return <LoginForm signupEnabled={signupEnabled} inviteToken={invite} oauthProviders={oauthProviders} />;
}
