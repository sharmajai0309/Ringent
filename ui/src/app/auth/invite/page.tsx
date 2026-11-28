import { InviteLanding } from "./InviteLanding";

export default async function InvitePage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string }>;
}) {
  const { token } = await searchParams;
  return <InviteLanding token={token ?? ""} />;
}
