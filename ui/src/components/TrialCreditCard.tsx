"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";

import {
    getPlatformSettingsApiV1SuperuserPlatformSettingsGet,
    savePlatformSettingsApiV1SuperuserPlatformSettingsPut,
} from "@/client/sdk.gen";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";

/** Superadmin: the credit a new business account starts with (rupees here, paise in the API). */
export function TrialCreditCard() {
    const [rupees, setRupees] = useState("");
    const [loaded, setLoaded] = useState(false);
    const [saving, setSaving] = useState(false);

    useEffect(() => {
        void (async () => {
            const res = await getPlatformSettingsApiV1SuperuserPlatformSettingsGet();
            if (res.error || !res.data) {
                toast.error(detailFromError(res.error, "Couldn't load the trial credit"));
                return;
            }
            setRupees(String(res.data.business_trial_credit_minor / 100));
            setLoaded(true);
        })();
    }, []);

    const paise = Math.round(Number(rupees) * 100);
    const valid = rupees.trim() !== "" && Number.isFinite(paise) && paise >= 0;

    const save = async () => {
        setSaving(true);
        try {
            const res = await savePlatformSettingsApiV1SuperuserPlatformSettingsPut({
                body: { business_trial_credit_minor: paise },
            });
            if (res.error) {
                toast.error(detailFromError(res.error, "Couldn't save the trial credit"));
                return;
            }
            toast.success("Trial credit saved. It applies to businesses that sign up from now on.");
        } finally {
            setSaving(false);
        }
    };

    return (
        <Card className="md:col-span-2">
            <CardHeader>
                <CardTitle>New business trial credit</CardTitle>
                <CardDescription>
                    Every business account gets this once, when it signs up. Developers and enterprise accounts do
                    not. Set 0 for no trial credit. Existing accounts are not changed.
                </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-wrap items-end gap-3">
                <div className="space-y-2">
                    <Label htmlFor="trial-credit">Amount (₹)</Label>
                    <Input
                        id="trial-credit"
                        type="number"
                        min={0}
                        step="1"
                        className="w-40"
                        value={rupees}
                        onChange={(e) => setRupees(e.target.value)}
                        disabled={!loaded}
                    />
                </div>
                <Button onClick={save} disabled={!loaded || saving || !valid}>
                    {saving ? "Saving..." : "Save"}
                </Button>
            </CardContent>
        </Card>
    );
}
