import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { BuyCreditsControl } from "./BuyCreditsControl";

vi.mock("posthog-js", () => ({ default: { capture: vi.fn() } }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/lib/billing/topup", async (orig) => ({ ...(await orig<typeof import("@/lib/billing/topup")>()), startTopUp: vi.fn() }));

// What GET /billing/credits returns for the approved packs (api/services/billing/config.py).
const tiers = [
    { amount: 500, bonus_percent: 0 },
    { amount: 1000, bonus_percent: 5 },
    { amount: 2500, bonus_percent: 10 },
    { amount: 5000, bonus_percent: 15 },
    { amount: 10000, bonus_percent: 20 },
];

const open = (props: Partial<React.ComponentProps<typeof BuyCreditsControl>> = {}) => {
    render(<BuyCreditsControl minTopUp={100} bonusTiers={tiers} {...props} />);
    fireEvent.click(screen.getByText("Add Credits"));
};
const packs = () => screen.getAllByRole("button").filter((b) => /^₹/.test(b.textContent ?? "") && b.hasAttribute("aria-pressed"));
const pack = (rupees: string) => packs().find((b) => new RegExp(`^₹${rupees}\\.00`).test(b.textContent ?? ""))!;
const status = () => screen.getByRole("status").textContent ?? "";

describe("top-up packs", () => {
    it.each([
        ["500", "0%", "You pay ₹500.00 and get ₹500.00 in credits."],
        ["1,000", "+5%", "You pay ₹1,000.00 and get ₹1,050.00 in credits (5% bonus)."],
        ["2,500", "+10%", "You pay ₹2,500.00 and get ₹2,750.00 in credits (10% bonus)."],
        ["5,000", "+15%", "You pay ₹5,000.00 and get ₹5,750.00 in credits (15% bonus)."],
        ["10,000", "+20%", "You pay ₹10,000.00 and get ₹12,000.00 in credits (20% bonus)."],
    ])("pack ₹%s shows %s and the exact credits", (rupees, label, summary) => {
        open();
        expect(within(pack(rupees)).getByText(label)).toBeTruthy();
        fireEvent.click(pack(rupees));
        expect(status()).toBe(summary);
    });

    it("offers exactly the packs the server sends, with no other amount", () => {
        open({ bonusTiers: [{ amount: 1000, bonus_percent: 7 }, { amount: 3000, bonus_percent: 9 }] });
        expect(packs().map((b) => b.textContent)).toEqual(["₹1,000.00+7%", "₹3,000.00+9%"]);
    });

    it("falls back to the built-in amounts, with no bonus label, until the server answers", () => {
        open({ bonusTiers: undefined });
        expect(packs().length).toBe(5);
        expect(screen.queryByText("0%")).toBeNull();
    });
});

describe("custom amount follows the server tiers (current rule: the highest tier reached applies to the whole amount)", () => {
    const type = (value: string) => fireEvent.change(screen.getByLabelText(/Custom amount/), { target: { value } });

    it.each([
        ["999", "You pay ₹999.00 and get ₹999.00 in credits."],
        ["1000", "You pay ₹1,000.00 and get ₹1,050.00 in credits (5% bonus)."],
        ["2499", "You pay ₹2,499.00 and get ₹2,623.95 in credits (5% bonus)."],
        ["9999", "You pay ₹9,999.00 and get ₹11,498.85 in credits (15% bonus)."],
        ["20000", "You pay ₹20,000.00 and get ₹24,000.00 in credits (20% bonus)."],
    ])("₹%s", (rupees, expected) => {
        open();
        type(rupees);
        expect(status()).toBe(expected);
    });

    it("an amount under the minimum gets no summary and cannot be paid", () => {
        open({ minTopUp: 500 });
        type("499");
        expect(screen.queryByRole("status")).toBeNull();
        const pay = screen.getAllByRole("button", { name: "Add Credits" }).at(-1) as HTMLButtonElement; // the trigger comes first
        expect(pay.disabled).toBe(true);
    });
});
