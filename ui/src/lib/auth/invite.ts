import { acceptInviteApiV1AuthInvitesAcceptPost } from "@/client/sdk.gen";
import { detailFromError } from "@/lib/apiError";

/**
 * Accept a team invite as the signed-in user and refresh the session cookie,
 * so the app opens in the new team. Returns an error message, or null on
 * success. Takes the token explicitly: right after sign-in the auth
 * interceptor isn't registered yet.
 */
export async function acceptInvite(inviteToken: string, accessToken: string): Promise<string | null> {
  const res = await acceptInviteApiV1AuthInvitesAcceptPost({
    body: { token: inviteToken },
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  if (res.error || !res.data) {
    return detailFromError(res.error, "Couldn't accept the invite");
  }
  await fetch("/api/auth/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token: accessToken, user: res.data }),
  });
  return null;
}
