import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import SupportPage from "./page";

const mocks = vi.hoisted(() => ({ api: vi.fn() }));
vi.mock("@/lib/platform", async (orig) => ({ ...(await orig<typeof import("@/lib/platform")>()), api: mocks.api }));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const ticket = (id: number, subject: string, status: string, priority = "normal") =>
    ({ id, subject, body: "b", status, priority, category: "billing", workflow_run_id: null, context: {}, created_at: "2026-11-01T10:00:00Z", updated_at: "2026-11-01T10:00:00Z", notes: [] });

beforeEach(() => {
    vi.clearAllMocks();
    mocks.api.mockResolvedValue({ items: [ticket(1, "Wallet not updated", "open", "urgent"), ticket(2, "Old issue", "resolved"), ticket(3, "Need info", "waiting_customer")] });
});

describe("support page", () => {
    it("shows the help centre answers and the ticket list with counts", async () => {
        render(<SupportPage />);
        expect(await screen.findByText("Wallet not updated")).toBeTruthy();
        expect(screen.getByText("How are calls charged?")).toBeTruthy();
        const group = screen.getByRole("group", { name: "Filter requests" });
        expect(within(group).getByRole("button", { name: /All\s*3/ })).toBeTruthy();
        expect(within(group).getByRole("button", { name: /Waiting for you\s*1/ })).toBeTruthy();
        expect(screen.getByText("urgent")).toBeTruthy();
    });

    it("filters requests by status group", async () => {
        render(<SupportPage />);
        await screen.findByText("Wallet not updated");
        fireEvent.click(screen.getByRole("button", { name: /Resolved\s*1/ }));
        expect(screen.queryByText("Wallet not updated")).toBeNull();
        expect(screen.getByText("Old issue")).toBeTruthy();
    });

    it("opens the request form from an answer with the category already chosen", async () => {
        render(<SupportPage />);
        await screen.findByText("Wallet not updated");
        fireEvent.click(screen.getAllByRole("button", { name: "Still stuck? Raise a request" })[0]);
        expect(await screen.findByText("New support request")).toBeTruthy();
        expect((screen.getByLabelText("About") as HTMLSelectElement).value).toBe("billing");
    });
});
