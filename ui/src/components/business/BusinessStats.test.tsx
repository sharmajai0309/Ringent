import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BusinessStats } from "./BusinessStats";

const mocks = vi.hoisted(() => ({
    getSummary: vi.fn(),
    auth: { loading: false, user: { email: "owner@example.com" } },
}));
vi.mock("@/client/sdk.gen", () => ({
    getBusinessSummaryReportApiV1OrganizationsReportsBusinessSummaryGet: mocks.getSummary,
}));
vi.mock("@/lib/auth", () => ({ useAuth: () => mocks.auth }));

const summary = (calls: number) => ({
    data: {
        days: 7,
        calls,
        bookings: calls ? 1 : 0,
        minutes: calls ? 4 : 0,
        daily: [{ date: "2026-10-23", calls, bookings: calls ? 1 : 0 }],
        recent: calls
            ? [{ run_id: 9, created_at: "2026-10-23T06:30:00Z", caller: "Asha", booked: true, seconds: 120 }]
            : [],
        flagged_count: 0,
        flagged: [],
    },
});

beforeEach(() => {
    vi.clearAllMocks();
});

describe("BusinessStats", () => {
    it("shows the numbers and the latest calls", async () => {
        mocks.getSummary.mockResolvedValue(summary(3));
        render(<BusinessStats />);
        await screen.findByText("Calls answered");
        expect(screen.getByText("Asha")).toBeTruthy();
        expect(screen.getByText("Booked")).toBeTruthy();
        expect(mocks.getSummary.mock.calls[0][0].query.days).toBe(7);
        expect(screen.getByText(/Busiest day:.*with 3 calls/)).toBeTruthy();
    });

    it("lists calls the owner flagged, with the note and a link to the call", async () => {
        const base = summary(3);
        mocks.getSummary.mockResolvedValue({
            data: {
                ...base.data,
                flagged_count: 2,
                flagged: [
                    { run_id: 9, workflow_id: 4, created_at: "2026-10-23T06:30:00Z", caller: "Asha", note: "asked the name twice" },
                ],
            },
        });
        render(<BusinessStats />);
        await screen.findByText("Calls to look at (2)");
        expect(screen.getByText(/asked the name twice/)).toBeTruthy();
    });

    it("shows no flagged list when nothing is flagged", async () => {
        mocks.getSummary.mockResolvedValue(summary(3));
        render(<BusinessStats />);
        await screen.findByText("Calls answered");
        expect(screen.queryByText(/Calls to look at/)).toBeNull();
    });

    it("asks for 30 days when the owner switches the range", async () => {
        mocks.getSummary.mockResolvedValue(summary(3));
        render(<BusinessStats />);
        await screen.findByText("Calls answered");
        fireEvent.click(screen.getByRole("button", { name: "30 days" }));
        await waitFor(() => expect(mocks.getSummary.mock.calls.at(-1)?.[0].query.days).toBe(30));
    });

    it("tells a new owner to make a test call when there are no calls", async () => {
        mocks.getSummary.mockResolvedValue(summary(0));
        render(<BusinessStats />);
        await screen.findByText(/No calls in the last 7 days/);
    });

    it("says so when the numbers cannot be loaded", async () => {
        mocks.getSummary.mockResolvedValue({ error: { detail: "boom" } });
        render(<BusinessStats />);
        await screen.findByText(/Couldn't load your calls/);
    });
});
