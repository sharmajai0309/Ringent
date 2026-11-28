"use client";

import { ArrowRight, Check, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { getProfileApiV1OnboardingProfileGet, saveProfileApiV1OnboardingProfilePut } from "@/client/sdk.gen";
import type { ProfileResponse } from "@/client/types.gen";
import { AccountTypePicker } from "@/components/AccountTypePicker";
import { AuthShell } from "@/components/auth/AuthShell";
import { AboutFields, BusinessFields } from "@/components/onboarding/ProfileFields";
import { Button } from "@/components/ui/button";
import { usePermissions } from "@/context/PermissionsContext";
import type { AccountType } from "@/lib/account-type";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import {
    aboutPayload,
    businessPayload,
    type FieldErrors,
    formFromProfile,
    type ProfileForm,
    validateAbout,
    validateBusiness,
} from "@/lib/onboarding-profile";

const TOTAL_STEPS = 3;

/** Step 1 is the account itself (sign-up); steps 2 and 3 are here. */
export default function OnboardingPage() {
    const { user, loading: authLoading } = useAuth();
    const { refresh } = usePermissions();
    const [profile, setProfile] = useState<ProfileResponse | null>(null);
    const [form, setForm] = useState<ProfileForm>(formFromProfile(null));
    const [accountType, setAccountType] = useState<AccountType>("business");
    const [step, setStep] = useState<2 | 3>(2);
    const [errors, setErrors] = useState<FieldErrors>({});
    const [saving, setSaving] = useState(false);
    const [done, setDone] = useState<{ credit: number } | null>(null);
    const loaded = useRef(false);

    useEffect(() => {
        if (authLoading || !user || loaded.current) return;
        loaded.current = true;
        void (async () => {
            const res = await getProfileApiV1OnboardingProfileGet();
            if (res.error || !res.data) {
                toast.error(detailFromError(res.error, "Couldn't load your details"));
                return;
            }
            if (res.data.completed || !res.data.can_edit_company) {
                // Nothing left to ask (or this member isn't the one who sets the company up).
                window.location.href = "/after-sign-in";
                return;
            }
            setProfile(res.data);
            setForm(formFromProfile(res.data));
            setAccountType(res.data.account_type);
            // Come back to where they stopped: step 2 is done once name and company are saved.
            if (res.data.name && res.data.company_name) setStep(3);
        })();
    }, [authLoading, user]);

    const change = (patch: Partial<ProfileForm>) => {
        setForm((current) => ({ ...current, ...patch }));
        setErrors((current) => {
            const next = { ...current };
            for (const key of Object.keys(patch) as (keyof ProfileForm)[]) delete next[key];
            return next;
        });
    };

    const save = async (body: Parameters<typeof saveProfileApiV1OnboardingProfilePut>[0]["body"]) => {
        setSaving(true);
        try {
            const res = await saveProfileApiV1OnboardingProfilePut({ body });
            if (res.error || !res.data) {
                toast.error(detailFromError(res.error, "Couldn't save. Please try again."));
                return null;
            }
            return res.data;
        } finally {
            setSaving(false);
        }
    };

    const continueFromAbout = async () => {
        const found = validateAbout(form);
        setErrors(found);
        if (Object.keys(found).length) return;
        if (await save(aboutPayload(form))) setStep(3);
    };

    const finish = async () => {
        const found = validateBusiness(form);
        setErrors(found);
        if (Object.keys(found).length) return;
        const saved = await save(businessPayload(form, accountType));
        if (!saved) return;
        await refresh();
        const credit = saved.trial_credit_minor ?? 0;
        setDone({ credit });
        setTimeout(() => {
            window.location.href = "/after-sign-in";
        }, credit ? 2500 : 1200);
    };

    if (done) {
        return (
            <AuthShell>
                <div className="space-y-3 text-center">
                    <div className="mx-auto flex size-12 items-center justify-center rounded-full bg-cta/15 text-cta">
                        <Check className="size-6" aria-hidden />
                    </div>
                    <h1 className="text-2xl font-semibold tracking-tight">You&apos;re all set</h1>
                    <p className="text-sm text-muted-foreground">
                        {done.credit > 0
                            ? `We added ₹${(done.credit / 100).toLocaleString("en-IN")} of trial credit to your wallet. Taking you to your workspace...`
                            : "Taking you to your workspace..."}
                    </p>
                </div>
            </AuthShell>
        );
    }

    return (
        <AuthShell>
            {!profile ? (
                <div className="flex justify-center py-10" role="status" aria-label="Loading">
                    <Loader2 className="size-6 animate-spin text-muted-foreground" />
                </div>
            ) : (
                <>
                    <div className="space-y-3">
                        <div className="flex items-center gap-2" aria-hidden>
                            {Array.from({ length: TOTAL_STEPS }, (_, index) => (
                                <span
                                    key={index}
                                    className={`h-1 flex-1 rounded-full ${index + 1 <= step ? "bg-cta" : "bg-border"}`}
                                />
                            ))}
                        </div>
                        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                            Step {step} of {TOTAL_STEPS}
                        </p>
                        <div className="space-y-1.5">
                            <h1 className="text-2xl font-semibold tracking-tight">
                                {step === 2 ? "Tell us about you and your company" : "What does your business do?"}
                            </h1>
                            <p className="text-sm text-muted-foreground">
                                {step === 2
                                    ? "This helps us set things up for you. Only the name and company are required."
                                    : "We use this to prepare the right setup for you."}
                            </p>
                        </div>
                    </div>

                    {step === 2 ? (
                        <>
                            <AboutFields form={form} errors={errors} onChange={change} disabled={saving} />
                            <Button className="relative h-11 w-full" onClick={() => void continueFromAbout()} disabled={saving}>
                                {saving ? "Saving..." : "Continue"}
                                {!saving && <ArrowRight className="absolute right-4 size-4" aria-hidden />}
                            </Button>
                        </>
                    ) : (
                        <>
                            <div className="space-y-2">
                                <p className="text-sm font-medium">What brings you here?</p>
                                <AccountTypePicker value={accountType} onChange={setAccountType} disabled={saving || profile.account_type_locked} />
                                {profile.account_type_locked && (
                                    <p className="text-xs text-muted-foreground">Ringent has set this for your workspace.</p>
                                )}
                            </div>
                            <BusinessFields form={form} errors={errors} onChange={change} disabled={saving} isBusiness={accountType === "business"} />
                            <div className="flex gap-3">
                                <Button variant="outline" className="h-11" onClick={() => setStep(2)} disabled={saving}>
                                    Back
                                </Button>
                                <Button className="relative h-11 flex-1" onClick={() => void finish()} disabled={saving}>
                                    {saving ? "Saving..." : "Finish setup"}
                                    {!saving && <ArrowRight className="absolute right-4 size-4" aria-hidden />}
                                </Button>
                            </div>
                        </>
                    )}
                </>
            )}
        </AuthShell>
    );
}
