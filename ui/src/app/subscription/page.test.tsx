import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SubscriptionPage from "./page";

const mocks = vi.hoisted(() => ({ api: vi.fn(), can: vi.fn(() => true) }));
vi.mock("@/lib/platform", async (orig) => ({ ...(await orig<typeof import("@/lib/platform")>()), api: mocks.api }));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: mocks.can }) }));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const used = { agents: 1, team_members: 1, call_minutes: 12.5, included_minutes: 12.5, storage_mb: 0.2 };
function reply(current: object, extra: object = {}, credits: object = {}) {
    mocks.api.mockImplementation(async (_m: string, url: string) => {
        if (url === "/organizations/subscription") return { current, plans: [], history: [], change_mode: "through_ringent", ...extra };
        if (url === "/organizations/billing/credits") return credits;
        return { rows: [] };
    });
}

beforeEach(() => { vi.clearAllMocks(); mocks.can.mockReturnValue(true); });

describe("subscription page", () => {
    it("says so when there is no plan, and shows no limits", async () => {
        reply({ plan: null, status: "no_plan", in_force: true, limits: {}, used });
        render(<SubscriptionPage />);
        expect((await screen.findAllByText("No plan")).length).toBe(2); // title and status chip
        expect(screen.getAllByText(/No limit/).length).toBe(4);
        expect(screen.queryByRole("alert")).toBeNull();
    });

    it("warns plainly when the subscription is not in force", async () => {
        reply({ plan: { code: "s", name: "Small", price_minor: null, currency: "INR", interval: "month" }, status: "expired", in_force: false, limits: { agents: 1 }, used });
        render(<SubscriptionPage />);
        expect((await screen.findByRole("alert")).textContent).toContain("not active");
        expect(screen.getByText("Expired")).toBeTruthy();
        expect(screen.getByText(/1 of 1/)).toBeTruthy();
        expect(screen.getByText(/Price set by Ringent/)).toBeTruthy();
    });

    it("hides the change controls from a member without billing.manage", async () => {
        mocks.can.mockReturnValue(false);
        reply({ plan: { code: "s", name: "Small", price_minor: 1000, currency: "INR", interval: "month" }, status: "active", in_force: true, limits: {}, used },
            { plans: [{ code: "b", name: "Big", description: null, price_minor: 5000, currency: "INR", interval: "month", trial_days: 0, limits: {}, features: [] }] });
        render(<SubscriptionPage />);
        await screen.findByText("Big");
        await waitFor(() => expect(screen.queryByText("Cancel at period end")).toBeNull());
        expect(screen.queryByText("Ask Ringent to switch")).toBeNull();
    });

    it("shows an error instead of a blank page when loading fails", async () => {
        mocks.api.mockRejectedValue(new Error("Boom"));
        render(<SubscriptionPage />);
        expect((await screen.findByRole("alert")).textContent).toBe("Boom");
    });

    const plan = (code: string, name: string, price: number, extra: object = {}) =>
        ({ code, name, description: null, price_minor: price, currency: "INR", interval: "month", trial_days: 0, limits: {}, features: [`${name} feature`], ...extra });
    const small = { code: "s", name: "Small", price_minor: 100000, currency: "INR", interval: "month" };

    it("shows included minutes left and the wallet balance next to the plan", async () => {
        reply({ plan: small, status: "active", in_force: true, limits: { included_minutes: 350 }, used: { ...used, included_minutes: 50 } }, {},
            { billing_enabled: true, remaining_credits: 1234.5, price_per_minute: 6 });
        render(<SubscriptionPage />);
        expect(await screen.findByText("300 min")).toBeTruthy();
        expect(screen.getByText(/1,234\.50/)).toBeTruthy();
        expect(screen.getByText(/at ₹6\.00 a minute/)).toBeTruthy();
    });

    it("asks before switching plans and sends the request only after confirming", async () => {
        reply({ plan: small, status: "active", in_force: true, limits: {}, used },
            { plans: [plan("s", "Small", 100000), plan("b", "Big", 500000)], change_mode: "self_serve" });
        render(<SubscriptionPage />);
        fireEvent.click(await screen.findByRole("button", { name: "Upgrade" }));
        expect(await screen.findByText("Switch to Big?")).toBeTruthy();
        expect(mocks.api).not.toHaveBeenCalledWith("POST", "/organizations/subscription/change", expect.anything());
        fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
        await waitFor(() => expect(mocks.api).toHaveBeenCalledWith("POST", "/organizations/subscription/change", { body: { plan_code: "b" } }));
    });

    it("offers a downgrade as a quieter button and a trial when there is no plan", async () => {
        reply({ plan: { ...small, code: "b", price_minor: 500000 }, status: "active", in_force: true, limits: {}, used },
            { plans: [plan("s", "Small", 100000), plan("b", "Big", 500000)], change_mode: "self_serve" });
        const first = render(<SubscriptionPage />);
        expect(await screen.findByRole("button", { name: "Downgrade" })).toBeTruthy();
        first.unmount();
        reply({ plan: null, status: "no_plan", in_force: true, limits: {}, used }, { plans: [plan("s", "Small", 100000, { trial_days: 7 })] });
        render(<SubscriptionPage />);
        expect(await screen.findByRole("button", { name: "Start 7-day trial" })).toBeTruthy();
    });
});
