// Shapes of the real-estate API answers that the generated client types as plain objects.

export type Property = {
    id: number;
    title: string;
    property_type: string;
    purpose: string;
    locality: string | null;
    city: string | null;
    address: string | null;
    price: string | null;
    area_sqft: string | null;
    bedrooms: number | null;
    bathrooms: number | null;
    status: string;
    seller_contact_id: number | null;
    seller: string | null;
    assigned_broker_id: number | null;
    broker: string | null;
    description: string | null;
    attributes: Record<string, string | number | boolean | null>;
    documents: { id: string; name: string; kind: string; note: string | null; reference: string | null; added_at: string }[];
};

export type PropertyDetail = Property & {
    listings: { id: number; channel: string; reference: string | null; price: string | null; status: string; listed_on: string }[];
    enquiries: { id: number; contact_id: number; name: string; status: string }[];
    site_visits: { id: number; starts_at: string; status: string; name: string; outcome: string | null; feedback: string | null }[];
    offers: { id: number; contact_id: number; name: string; amount: string; status: string }[];
};

export type Party = {
    contact_id: number;
    name: string | null;
    phone: string | null;
    email: string | null;
    roles: string[];
    looking_to: string | null;
    budget_min: string | null;
    budget_max: string | null;
    preferred_locations: string | null;
    property_types: string[];
    notes: string | null;
};

export type Enquiry = {
    id: number;
    contact_id: number;
    name: string | null;
    phone: string | null;
    property_id: number | null;
    property: string | null;
    assigned_broker_id: number | null;
    broker: string | null;
    status: string;
    channel: string | null;
    budget: string | null;
    notes: string | null;
    created_at: string;
};

export type Visit = {
    id: number;
    appointment_id: number;
    property_id: number;
    property: string | null;
    contact_id: number;
    name: string | null;
    phone: string | null;
    broker: string | null;
    starts_at: string;
    ends_at: string;
    status: string;
    outcome: string | null;
    feedback: string | null;
};

export type Offer = { id: number; property_id: number; contact_id: number; amount: string; status: string; notes: string | null };
export type Broker = { id: number; name: string; job_title: string | null; phone: string | null; active: boolean; properties: number; open_enquiries: number };

export type EstateOverview = {
    properties_by_status: Record<string, number>;
    properties_total: number;
    enquiries_in_period: Record<string, number>;
    open_enquiries: number;
    upcoming_site_visits: number;
    site_visits_completed_in_period: number;
    open_offers: number;
    open_offers_value: string;
    buyers: number;
    sellers: number;
    period: { from: string; to: string };
};

export const PROPERTY_TYPES = ["apartment", "villa", "house", "plot", "commercial", "other"] as const;
