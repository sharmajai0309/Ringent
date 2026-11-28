// Shapes of the gym API answers that the generated client types as plain objects.

export type GymOverview = {
    as_of: string;
    period: { from: string; to: string };
    active_members: number;
    new_members: number;
    expiring_soon: number;
    expired: number;
    on_hold: number;
    upcoming: number;
    trial_enquiries: number;
    open_leads: number;
    appointments_today: number;
    attendance_today: number;
    follow_ups_open: number;
    follow_ups_overdue: number;
    trainers_available_today: number;
    attendance_by_day: { day: string; members: number }[];
    joined_by_month: { month: string; members: number }[];
    recent_activity: { kind: string; summary: string; created_at: string; contact_id: number | null }[];
    // Present only for roles allowed to see payments.
    pending_payments?: number;
    outstanding_amount?: string;
    collected_in_period?: string;
    collected_by_month?: { month: string; amount: string }[];
};

export type MembershipCard = {
    id: number;
    plan_id: number | null;
    plan_name: string | null;
    starts_on: string;
    ends_on: string;
    original_ends_on: string | null;
    state: string;
    days_left: number;
    on_hold: boolean;
    renewed_from_id: number | null;
    price?: string | null;
    discount?: string | null;
    paid?: string | null;
    due?: string | null;
    payment_status?: string | null;
    notes: string | null;
};

export type Payment = {
    id: number;
    contact_id: number;
    membership_id: number | null;
    kind: string;
    amount: string;
    method: string;
    paid_on: string;
    reference: string | null;
    notes: string | null;
};

export type MemberDetail = {
    contact_id: number;
    name: string | null;
    phone: string | null;
    email: string | null;
    lifecycle: string;
    member_code: string | null;
    joined_on: string | null;
    address: string | null;
    emergency_contact_name: string | null;
    emergency_contact_phone: string | null;
    notes: string | null;
    trainer: { id: number; name: string } | null;
    memberships: MembershipCard[];
    current_membership_id: number | null;
    freeze_allowance: { allowance_days: number; used_days: number; remaining_days: number } | null;
    attendance: { visits_last_30_days: number; visits_total: number; last_visit: string | null; absences: number };
    payments: Payment[] | null;
    appointments: { id: number; kind: string; starts_at: string; status: string }[];
    follow_ups: { id: number; title: string; due_at: string | null; status: string }[];
};

export type Freeze = {
    id: number;
    membership_id: number;
    starts_on: string;
    ends_on: string;
    days: number;
    reason: string | null;
    status: string;
    extended_days: number;
    member_name?: string;
    contact_id?: number;
};

export type MembershipDetail = {
    id: number;
    contact_id: number;
    plan: { id: number; name: string } | null;
    starts_on: string;
    ends_on: string;
    original_ends_on: string | null;
    state: string;
    status: string;
    cancel_reason: string | null;
    renewed_from_id: number | null;
    freezes: Freeze[];
    freeze_allowance: { allowance_days: number; used_days: number; remaining_days: number };
    history: { id: number; kind: string; summary: string; created_at: string; actor_user_id: number | null }[];
    price?: string | null;
    discount?: string | null;
    paid?: string | null;
    due?: string | null;
    payment_status?: string | null;
};

export type FreezePolicy = {
    allowance_days: number;
    min_days: number;
    max_days_per_freeze: number | null;
    requires_approval: boolean;
    extend_expiry: boolean;
};

export type Trainer = {
    id: number;
    name: string;
    job_title: string | null;
    specialization: string | null;
    phone: string | null;
    active: boolean;
    assigned_members: number;
    sessions_today: number;
    appointments_today: number;
    shifts_today: { start: string; end: string }[];
    on_leave_today: boolean;
    available_today: boolean;
};

export type GymSession = {
    id: number;
    kind: string;
    title: string;
    staff_id: number | null;
    trainer: string | null;
    starts_at: string;
    ends_at: string;
    capacity: number;
    booked: number;
    status: string;
    location: string | null;
};

export type Booking = { id: number; contact_id: number; name: string | null; status: string };

export type AttendanceVisit = {
    id: number;
    contact_id: number;
    name: string | null;
    member_code: string | null;
    checked_in_at: string;
    checked_out_at: string | null;
    source: string;
};
