import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CostsPage from "./page";

const mocks = vi.hoisted(() => ({ getCosts: vi.fn() }));
vi.mock("@/client/sdk.gen", () => ({ getCostReportApiV1SuperuserCostsGet: mocks.getCosts }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { id: 1 }, loading: false }) }));

const totals = (our: number, charged: number, extra = {}) => ({
  runs: 3, text_chats: 1, call_minutes: 4, charged, our_cost: our, margin: charged - our,
  our_llm: our * 0.1, our_stt: our * 0.3, our_tts: our * 0.6, telephony: 0.8,
  managed_runs: 3, unpriced_runs: 0, uncosted_runs: 0, ...extra,
});

const report = {
  month: "2026-10", currency: "INR", usd_inr: 84,
  platform: totals(9, 12, { uncosted_runs: 2 }),
  organizations: [
    { organization_id: 2, name: "Loss Gym", balance: 10, ...totals(5, 4), users: [] },
    { organization_id: 1, name: "Happy Salon", balance: 50, ...totals(4, 8),
      users: [{ user_id: 10, email: "owner@salon.test", ...totals(4, 8) }] },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getCosts.mockResolvedValue({ data: report });
});

describe("superadmin costs", () => {
  it("shows platform totals, cost by type and a backfill warning", async () => {
    render(<CostsPage />);
    expect(await screen.findByText("Charged to customers")).toBeTruthy();
    expect(screen.getByText("₹12.00")).toBeTruthy();
    expect(screen.getByText(/2 runs are not costed yet/)).toBeTruthy();
    expect(screen.getByText("Voice (text to speech)")).toBeTruthy();
    expect(screen.getByText("60%")).toBeTruthy();
  });

  it("marks a customer we lose money on and opens its agent owners", async () => {
    render(<CostsPage />);
    const loss = (await screen.findByText("Loss Gym")).closest("tr")!;
    expect(within(loss).getByText("-₹1.00").className).toContain("text-red");

    expect(screen.queryByText("owner@salon.test")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Happy Salon/ }));
    expect(screen.getByText("owner@salon.test")).toBeTruthy();
  });

  it("warns when the DeepSeek balance is low, and only then", async () => {
    mocks.getCosts.mockResolvedValue({ data: { ...report, deepseek_balance_usd: 0.4 } });
    const { unmount } = render(<CostsPage />);
    expect((await screen.findByRole("alert")).textContent).toContain("$0.40");
    unmount();

    mocks.getCosts.mockResolvedValue({ data: { ...report, deepseek_balance_usd: 1.99 } });
    render(<CostsPage />);
    await screen.findByText("Loss Gym");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reloads for another month", async () => {
    render(<CostsPage />);
    await screen.findByText("Loss Gym");
    fireEvent.change(screen.getByLabelText("Month (UTC)"), { target: { value: "2026-09" } });
    await vi.waitFor(() => expect(mocks.getCosts).toHaveBeenLastCalledWith({ query: { month: "2026-09" } }));
  });
});
