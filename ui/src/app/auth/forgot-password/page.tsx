import { getCaptchaSiteKey } from "@/lib/auth/config";

import { ForgotPasswordForm } from "./ForgotPasswordForm";

export const dynamic = "force-dynamic";

export default async function ForgotPasswordPage() {
  return <ForgotPasswordForm captchaSiteKey={await getCaptchaSiteKey()} />;
}
