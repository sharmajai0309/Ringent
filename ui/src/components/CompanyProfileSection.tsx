"use client";

import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { getProfileApiV1OnboardingProfileGet, saveProfileApiV1OnboardingProfilePut } from "@/client/sdk.gen";
import type { ProfileResponse } from "@/client/types.gen";
import { AboutFields, BusinessFields } from "@/components/onboarding/ProfileFields";
import { Button } from "@/components/ui/button";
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

/** Settings: the same questions as the first-run steps, for editing later. */
export function CompanyProfileSection() {
    const { user, loading: authLoading } = useAuth();
    const [profile, setProfile] = useState<ProfileResponse | null>(null);
    const [form, setForm] = useState<ProfileForm>(formFromProfile(null));
    const [errors, setErrors] = useState<FieldErrors>({});
    const [saving, setSaving] = useState(false);
    const loaded = useRef(false);

    useEffect(() => {
        if (authLoading || !user || loaded.current) return;
        loaded.current = true;
        void (async () => {
            const res = await getProfileApiV1OnboardingProfileGet();
            if (res.error || !res.data) {
                toast.error(detailFromError(res.error, "Couldn't load the company profile"));
                return;
            }
            setProfile(res.data);
            setForm(formFromProfile(res.data));
        })();
    }, [authLoading, user]);

    if (!profile) return <p className="text-sm text-muted-foreground">Loading...</p>;

    const change = (patch: Partial<ProfileForm>) => setForm((current) => ({ ...current, ...patch }));

    const save = async () => {
        const found = { ...validateAbout(form), ...validateBusiness(form) };
        setErrors(found);
        if (Object.keys(found).length) return;
        setSaving(true);
        try {
            const res = await saveProfileApiV1OnboardingProfilePut({
                body: { ...aboutPayload(form), ...businessPayload(form, profile.account_type) },
            });
            if (res.error || !res.data) {
                toast.error(detailFromError(res.error, "Couldn't save the company profile"));
                return;
            }
            setProfile(res.data);
            toast.success("Company profile saved");
        } finally {
            setSaving(false);
        }
    };

    return (
        <div className="space-y-6">
            <AboutFields form={form} errors={errors} onChange={change} disabled={saving} />
            <BusinessFields form={form} errors={errors} onChange={change} disabled={saving} isBusiness={profile.account_type === "business"} />
            <Button onClick={() => void save()} disabled={saving}>
                {saving ? "Saving..." : "Save"}
            </Button>
        </div>
    );
}
