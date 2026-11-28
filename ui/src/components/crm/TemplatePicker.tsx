"use client";

import { useState } from "react";
import { toast } from "sonner";

import { installTemplateApiV1CrmTemplatesTemplateKeyInstallPost } from "@/client/sdk.gen";
import type { TemplateOut } from "@/client/types.gen";
import { Button } from "@/components/ui/button";
import { StatusChip } from "@/components/ui/status-chip";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { useCrmMeta } from "@/lib/crm";

/** Business templates: install adds stages, sources, fields and module screens. Installing
 * again or upgrading only adds; nothing the owner changed is overwritten. */
export function TemplatePicker({ compact = false }: { compact?: boolean }) {
    const { meta, reload } = useCrmMeta();
    const { can } = usePermissions();
    const [busy, setBusy] = useState<string | null>(null);
    const templates = meta?.templates ?? [];

    const install = async (t: TemplateOut) => {
        setBusy(t.key);
        const response = await installTemplateApiV1CrmTemplatesTemplateKeyInstallPost({ path: { template_key: t.key } });
        setBusy(null);
        if (response.error || !response.data) {
            toast.error(detailFromError(response.error, "Could not install"));
            return;
        }
        const added = response.data.added;
        toast.success(`${t.name} ready: ${added.stages} stages, ${added.lead_sources} sources, ${added.custom_fields} fields added`);
        await reload();
    };

    return (
        <div className={compact ? "grid gap-3 md:grid-cols-2" : "grid gap-4 md:grid-cols-2"}>
            {templates.map((t) => (
                <div key={t.key} className="flex flex-col justify-between gap-3 rounded-xl border bg-card p-4">
                    <div>
                        <div className="flex flex-wrap items-center gap-2">
                            <p className="font-semibold">{t.name}</p>
                            {t.installed_version != null && <StatusChip tone="success">Installed v{t.installed_version}</StatusChip>}
                            {t.upgrade_available && <StatusChip tone="info">v{t.version} available</StatusChip>}
                        </div>
                        <p className="mt-1 text-sm text-muted-foreground">{t.description}</p>
                        {!compact && (
                            <details className="mt-2 text-sm">
                                <summary className="cursor-pointer text-muted-foreground">What it adds</summary>
                                <ul className="mt-2 list-disc space-y-1 pl-5">
                                    <li>Screens: {t.modules.join(", ").replace(/_/g, " ")}</li>
                                    <li>Agent CRM functions: {t.agent_operations.join(", ").replace(/_/g, " ")}</li>
                                    <li>Knowledge to write: {t.knowledge_guide.map((g) => String(g.section)).join(", ")}</li>
                                </ul>
                            </details>
                        )}
                    </div>
                    {can("crm.settings.manage") && (t.installed_version == null || t.upgrade_available) && (
                        <Button className="self-start" disabled={busy !== null} onClick={() => install(t)}>
                            {busy === t.key ? "Installing…" : t.installed_version == null ? "Install" : "Upgrade"}
                        </Button>
                    )}
                </div>
            ))}
        </div>
    );
}
