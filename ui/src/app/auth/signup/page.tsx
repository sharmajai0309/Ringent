import { parseAccountType } from "@/lib/account-type";
import { getCaptchaSiteKey, getOAuthProviders } from "@/lib/auth/config";

import { SignupForm } from "./SignupForm";

// Read the CAPTCHA setting at request time, not at build time.
export const dynamic = "force-dynamic";

export default async function SignupPage({
  searchParams,
}: {
  searchParams: Promise<{ invite?: string; type?: string }>;
}) {
  const [{ invite, type }, captchaSiteKey, oauthProviders] = await Promise.all([
    searchParams,
    getCaptchaSiteKey(),
    getOAuthProviders(),
  ]);
  return (
    <SignupForm
      inviteToken={invite}
      captchaSiteKey={captchaSiteKey}
      initialType={parseAccountType(type) ?? undefined}
      oauthProviders={oauthProviders}
    />
  );
}
