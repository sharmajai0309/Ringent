import type { ReactNode } from "react";

import { PageRequiresPermission } from "@/components/RequirePermission";

export default function Layout({ children }: { children: ReactNode }) {
  return <PageRequiresPermission permission="api_keys.manage">{children}</PageRequiresPermission>;
}
