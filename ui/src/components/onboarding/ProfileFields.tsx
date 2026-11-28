"use client";

import { Building2, Globe, MapPin, Phone, User } from "lucide-react";

import { IconInput } from "@/components/auth/IconInput";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import {
    BUSINESS_TYPES,
    CALL_USES,
    type FieldErrors,
    INDIAN_STATES,
    JOB_TITLES,
    MONTHLY_CALLS,
    type Option,
    type ProfileForm,
    SOURCES,
    TEAM_SIZES,
} from "@/lib/onboarding-profile";
import { cn } from "@/lib/utils";

type Props = {
    form: ProfileForm;
    errors: FieldErrors;
    onChange: (patch: Partial<ProfileForm>) => void;
    disabled?: boolean;
};

function Field({ id, label, optional, error, children }: { id: string; label: string; optional?: boolean; error?: string; children: React.ReactNode }) {
    return (
        <div className="space-y-2">
            <Label htmlFor={id}>
                {label} {optional && <span className="font-normal text-muted-foreground">(optional)</span>}
            </Label>
            {children}
            {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
        </div>
    );
}

function SelectField({
    id, value, options, placeholder, onChange, disabled,
}: { id: string; value: string; options: Option[]; placeholder: string; onChange: (value: string) => void; disabled?: boolean }) {
    return (
        <Select value={value} onValueChange={onChange} disabled={disabled}>
            <SelectTrigger id={id} className="h-11 w-full bg-background/40">
                <SelectValue placeholder={placeholder} />
            </SelectTrigger>
            <SelectContent>
                {options.map((option) => (
                    <SelectItem key={option.value} value={option.value}>{option.label}</SelectItem>
                ))}
            </SelectContent>
        </Select>
    );
}

/** Step 2: who you are and your company. */
export function AboutFields({ form, errors, onChange, disabled }: Props) {
    return (
        <div className="space-y-4">
            <Field id="name" label="Full name" error={errors.name}>
                <IconInput icon={User} id="name" autoComplete="name" placeholder="Asha Rao" value={form.name} disabled={disabled}
                    onChange={(e) => onChange({ name: e.target.value })} />
            </Field>
            <Field id="company_name" label="Company or business name" error={errors.company_name}>
                <IconInput icon={Building2} id="company_name" autoComplete="organization" placeholder="Glow Salon" value={form.company_name} disabled={disabled}
                    onChange={(e) => onChange({ company_name: e.target.value })} />
            </Field>
            <Field id="phone" label="Mobile number" optional error={errors.phone}>
                <IconInput icon={Phone} id="phone" type="tel" autoComplete="tel" placeholder="98765 43210" value={form.phone} disabled={disabled}
                    onChange={(e) => onChange({ phone: e.target.value })} />
            </Field>
            <Field id="job_title" label="Your role" optional>
                <SelectField id="job_title" value={form.job_title} options={JOB_TITLES} placeholder="Select your role" disabled={disabled}
                    onChange={(value) => onChange({ job_title: value })} />
            </Field>
            <Field id="website" label="Company website" optional error={errors.website}>
                <IconInput icon={Globe} id="website" type="url" autoComplete="url" placeholder="www.example.com" value={form.website} disabled={disabled}
                    onChange={(e) => onChange({ website: e.target.value })} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
                <Field id="city" label="City" optional>
                    <IconInput icon={MapPin} id="city" autoComplete="address-level2" placeholder="Pune" value={form.city} disabled={disabled}
                        onChange={(e) => onChange({ city: e.target.value })} />
                </Field>
                <Field id="state" label="State" optional>
                    <SelectField id="state" value={form.state} options={INDIAN_STATES.map((s) => ({ value: s, label: s }))} placeholder="Select state" disabled={disabled}
                        onChange={(value) => onChange({ state: value })} />
                </Field>
            </div>
        </div>
    );
}

/** Step 3 (below the nature cards): what the business does and how it will use calls. */
export function BusinessFields({ form, errors, onChange, disabled, isBusiness }: Props & { isBusiness: boolean }) {
    return (
        <div className="space-y-4">
            <div className="space-y-2">
                <Label id="business-type-label">{isBusiness ? "What kind of business is it?" : "Which area fits best?"}</Label>
                <div role="radiogroup" aria-labelledby="business-type-label" className="flex flex-wrap gap-2">
                    {BUSINESS_TYPES.map((type) => {
                        const selected = form.business_type === type.value;
                        return (
                            <button
                                key={type.value}
                                type="button"
                                role="radio"
                                aria-checked={selected}
                                disabled={disabled}
                                onClick={() => onChange({ business_type: type.value })}
                                className={cn(
                                    "cursor-pointer rounded-full border px-3.5 py-1.5 text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-60",
                                    selected ? "border-primary bg-primary/10 text-foreground" : "border-border text-muted-foreground hover:border-foreground/40 hover:text-foreground",
                                )}
                            >
                                {type.label}
                            </button>
                        );
                    })}
                </div>
                {errors.business_type && <p role="alert" className="text-xs text-destructive">{errors.business_type}</p>}
            </div>
            <Field id="call_use" label="How will you use calls?" optional>
                <SelectField id="call_use" value={form.call_use} options={CALL_USES} placeholder="Select" disabled={disabled}
                    onChange={(value) => onChange({ call_use: value })} />
            </Field>
            <div className="grid gap-4 sm:grid-cols-2">
                <Field id="monthly_calls" label="Calls per month" optional>
                    <SelectField id="monthly_calls" value={form.monthly_calls} options={MONTHLY_CALLS} placeholder="Estimate" disabled={disabled}
                        onChange={(value) => onChange({ monthly_calls: value })} />
                </Field>
                <Field id="team_size" label="Team size" optional>
                    <SelectField id="team_size" value={form.team_size} options={TEAM_SIZES} placeholder="Select" disabled={disabled}
                        onChange={(value) => onChange({ team_size: value })} />
                </Field>
            </div>
            <Field id="source" label="How did you hear about us?" optional>
                <SelectField id="source" value={form.source} options={SOURCES} placeholder="Select" disabled={disabled}
                    onChange={(value) => onChange({ source: value })} />
            </Field>
        </div>
    );
}
