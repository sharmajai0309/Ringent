import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { WalletCard } from "./WalletCard";

const mocks = vi.hoisted(() => ({ getCredits: vi.fn() }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("@/client/sdk.gen", () => ({ getBillingCreditsApiV1OrganizationsBillingCreditsGet: mocks.getCredits }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ loading: false, user: { email: "o@example.com" } }) }));
vi.mock("@/components/billing/BuyCreditsControl", () => ({ BuyCreditsControl: () => null }));

const credits = (remaining: number, billing = true) => ({
    data: {
        remaining_credits: remaining, ledger_entries: [], payments_enabled: true, billing_enabled: billing,
        price_per_minute: 400, min_topup: 10000, account: { currency: "INR" },
    },
});

beforeEach(() => vi.clearAllMocks());

describe("WalletCard low balance", () => {
    it("warns when about ten minutes or fewer are left", async () => {
        mocks.getCredits.mockResolvedValue(credits(3600));
        render(<WalletCard />);
        await screen.findByText(/balance is running low/i);
    });

    it("says calls stop when the balance is finished", async () => {
        mocks.getCredits.mockResolvedValue(credits(100));
        render(<WalletCard />);
        await screen.findByText(/balance is finished/i);
    });

    it("stays quiet with plenty of balance, or when billing is off", async () => {
        mocks.getCredits.mockResolvedValue(credits(40000));
        const view = render(<WalletCard />);
        await screen.findByText(/per minute/i);
        expect(screen.queryByRole("status")).toBeNull();
        view.unmount();
        mocks.getCredits.mockResolvedValue(credits(100, false));
        render(<WalletCard />);
        await screen.findByText(/per minute/i);
        expect(screen.queryByRole("status")).toBeNull();
    });
});
