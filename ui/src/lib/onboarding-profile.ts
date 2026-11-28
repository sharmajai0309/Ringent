import type { ProfileResponse, ProfileUpdate } from "@/client/types.gen";

/** What the first-run steps and the Settings card ask, and the labels for each answer. */
export type Option = { value: string; label: string };

export const JOB_TITLES: Option[] = [
    { value: "owner", label: "Owner or founder" },
    { value: "manager", label: "Manager" },
    { value: "developer", label: "Developer" },
    { value: "other", label: "Other" },
];

export const BUSINESS_TYPES: Option[] = [
    { value: "salon", label: "Salon or spa" },
    { value: "clinic", label: "Clinic or doctor" },
    { value: "real_estate", label: "Real estate" },
    { value: "restaurant", label: "Restaurant" },
    { value: "gym", label: "Gym or fitness" },
    { value: "coaching", label: "Coaching institute" },
    { value: "car_service", label: "Car or bike service" },
    { value: "shop", label: "Shop or retail" },
    { value: "other", label: "Something else" },
];

export const CALL_USES: Option[] = [
    { value: "inbound", label: "Answer incoming calls" },
    { value: "outbound", label: "Make outgoing calls" },
    { value: "both", label: "Both" },
];

export const MONTHLY_CALLS: Option[] = [
    { value: "under_500", label: "Under 500" },
    { value: "500_to_5000", label: "500 to 5,000" },
    { value: "over_5000", label: "Over 5,000" },
];

export const TEAM_SIZES: Option[] = [
    { value: "solo", label: "Just me" },
    { value: "2_10", label: "2 to 10" },
    { value: "11_50", label: "11 to 50" },
    { value: "over_50", label: "More than 50" },
];

export const SOURCES: Option[] = [
    { value: "search", label: "Google or search" },
    { value: "friend", label: "A friend or colleague" },
    { value: "social", label: "Social media" },
    { value: "event", label: "An event" },
    { value: "other", label: "Somewhere else" },
];

export const INDIAN_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
    "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
];

/** Everything the form edits, as strings ("" means not answered). */
export type ProfileForm = {
    name: string;
    phone: string;
    job_title: string;
    company_name: string;
    website: string;
    city: string;
    state: string;
    business_type: string;
    call_use: string;
    monthly_calls: string;
    team_size: string;
    source: string;
};

export function formFromProfile(profile: ProfileResponse | null): ProfileForm {
    return {
        name: profile?.name ?? "",
        phone: profile?.phone ?? "",
        job_title: profile?.job_title ?? "",
        company_name: profile?.company_name ?? "",
        website: profile?.website ?? "",
        city: profile?.city ?? "",
        state: profile?.state ?? "",
        business_type: profile?.business_type ?? "",
        call_use: profile?.call_use ?? "",
        monthly_calls: profile?.monthly_calls ?? "",
        team_size: profile?.team_size ?? "",
        source: profile?.source ?? "",
    };
}

/** Same rule as the server (api/schemas/onboarding_profile.py): an Indian mobile or an international +number. */
export function isValidPhone(value: string): boolean {
    const cleaned = value.replace(/[\s\-().]/g, "");
    if (cleaned.startsWith("+")) return /^\+\d{10,15}$/.test(cleaned);
    let digits = cleaned;
    if (digits.startsWith("091")) digits = digits.slice(3);
    else if (digits.startsWith("91") && digits.length === 12) digits = digits.slice(2);
    else if (digits.startsWith("0") && digits.length === 11) digits = digits.slice(1);
    return /^[6-9]\d{9}$/.test(digits);
}

export function isValidWebsite(value: string): boolean {
    try {
        const url = new URL(value.includes("://") ? value : `https://${value}`);
        return (url.protocol === "http:" || url.protocol === "https:") && url.hostname.includes(".");
    } catch {
        return false;
    }
}

export type FieldErrors = Partial<Record<keyof ProfileForm, string>>;

/** Step 2: your name and company are required; the rest only has to be valid when filled in. */
export function validateAbout(form: ProfileForm): FieldErrors {
    const errors: FieldErrors = {};
    if (!form.name.trim()) errors.name = "Enter your full name";
    if (!form.company_name.trim()) errors.company_name = "Enter your company or business name";
    if (form.phone.trim() && !isValidPhone(form.phone)) errors.phone = "Enter a valid mobile number";
    if (form.website.trim() && !isValidWebsite(form.website)) errors.website = "Enter a website like www.example.com";
    return errors;
}

/** Step 3: the business type is required. The nature always has a value (a card is always selected). */
export function validateBusiness(form: ProfileForm): FieldErrors {
    return form.business_type ? {} : { business_type: "Choose what describes you best" };
}

export function aboutPayload(form: ProfileForm): ProfileUpdate {
    return {
        name: form.name,
        company_name: form.company_name,
        phone: form.phone,
        job_title: form.job_title as ProfileUpdate["job_title"],
        website: form.website,
        city: form.city,
        state: form.state,
    };
}

export function businessPayload(form: ProfileForm, accountType: NonNullable<ProfileUpdate["account_type"]>): ProfileUpdate {
    return {
        account_type: accountType,
        business_type: form.business_type as ProfileUpdate["business_type"],
        call_use: form.call_use as ProfileUpdate["call_use"],
        monthly_calls: form.monthly_calls as ProfileUpdate["monthly_calls"],
        team_size: form.team_size as ProfileUpdate["team_size"],
        source: form.source as ProfileUpdate["source"],
    };
}
