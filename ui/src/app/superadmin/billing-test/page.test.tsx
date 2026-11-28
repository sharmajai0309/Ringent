import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BillingTestPage from "./page";

const mocks = vi.hoisted(() => ({
    status: vi.fn(), orgs: vi.fn(), wallet: vi.fn(), grant: vi.fn(),
}));
vi.mock("@/client/sdk.gen", () => ({
    getStatusApiV1SuperuserBillingTestStatusGet: mocks.status,
    listOrganizationsApiV1SuperuserBillingTestOrganizationsGet: mocks.orgs,
    getOrganizationWalletApiV1SuperuserBillingTestOrganizationsOrganizationIdGet: mocks.wallet,
    grantApiV1SuperuserBillingTestGrantPost: mocks.grant,
    bonusPreviewApiV1SuperuserBillingTestBonusPreviewGet: vi.fn(async () => ({ data: { bonus_minor: 5000, credit_minor: 105000 } })),
    changePlanApiV1SuperuserBillingTestPlanPost: vi.fn(),
    simulateCallApiV1SuperuserBillingTestCallsPost: vi.fn(),
    simulatePaymentApiV1SuperuserBillingTestPaymentsPost: vi.fn(),
    simulateRefundApiV1SuperuserBillingTestRefundsPost: vi.fn(),
}));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { id: "u" }, loading: false }) }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const status = (enabled: boolean) => ({ data: { enabled, environment: "local", max_grant_minor: 1000000, daily_cap_minor: 5000000, min_topup_minor: 10000, currency: "INR", gateway_configured: false } });
const wallet = { data: { organization_id: 7, balance_minor: 50000, currency: "INR", plan_code: null, ledger: [
    { id: 1, entry_type: "grant", amount_minor: 50000, balance_after_minor: 50000, description: "Test credit", created_at: "2026-11-05T10:00:00Z", is_test: true },
] } };

beforeEach(() => {
    vi.clearAllMocks();
    mocks.orgs.mockResolvedValue({ data: [{ id: 7, name: "FitZone" }] });
    mocks.wallet.mockResolvedValue(wallet);
    mocks.grant.mockResolvedValue({ data: { balance_minor: 70000 } });
});

describe("billing test page", () => {
    it("explains how to switch it on and shows no controls while it is off", async () => {
        mocks.status.mockResolvedValue(status(false));
        render(<BillingTestPage />);
        expect(await screen.findByText(/switched off on this server/)).toBeTruthy();
        expect(screen.queryByLabelText("Organization")).toBeNull();
        expect(mocks.orgs).not.toHaveBeenCalled();
    });

    it("lists organizations, marks test ledger rows and adds credit in rupees", async () => {
        mocks.status.mockResolvedValue(status(true));
        render(<BillingTestPage />);
        fireEvent.change(await screen.findByLabelText("Organization"), { target: { value: "7" } });
        expect(await screen.findByText("TEST")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Amount (Rs)", { selector: "#bt-grant" }), { target: { value: "200" } });
        fireEvent.click(screen.getByRole("button", { name: "Add credit" }));
        await waitFor(() => expect(mocks.grant).toHaveBeenCalledWith({ body: { organization_id: 7, amount_minor: 20000 } }));
    });
});
