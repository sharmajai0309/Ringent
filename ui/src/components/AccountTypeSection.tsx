"use client";

import { useState } from "react";
import { toast } from "sonner";

import { changeAccountTypeApiV1OrganizationsAccountTypePut } from "@/client/sdk.gen";
import { AccountTypePicker } from "@/components/AccountTypePicker";
import { Button } from "@/components/ui/button";
import { usePermissions } from "@/context/PermissionsContext";
import { type AccountType } from "@/lib/account-type";
import { detailFromError } from "@/lib/apiError";

export function AccountTypeSection() {
    const { accountType, accountTypeLocked, refresh } = usePermissions();
    const [choice, setChoice] = useState<AccountType | null>(null);
    const [saving, setSaving] = useState(false);

    const current = accountType ?? "developer";
    const selected = choice ?? current;

    const save = async () => {
        setSaving(true);
        try {
            const res = await changeAccountTypeApiV1OrganizationsAccountTypePut({ body: { account_type: selected } });
            if (res.error) {
                toast.error(detailFromError(res.error, "Couldn't change the account type"));
                return;
            }
            await refresh();
            setChoice(null);
            toast.success("Account type updated");
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="space-y-4">
            <AccountTypePicker value={selected} onChange={setChoice} disabled={accountTypeLocked || saving} />
            <p className="text-xs text-muted-foreground">
                {accountTypeLocked
                    ? "Ringent has set the account type for this workspace. Contact support to change it."
                    : "This only changes your start screen and menu. Your agents, numbers and data stay as they are."}
            </p>
            {!accountTypeLocked && (
                <Button onClick={save} disabled={saving || selected === current}>
                    {saving ? "Saving..." : "Save"}
                </Button>
            )}
        </div>
    );
}
