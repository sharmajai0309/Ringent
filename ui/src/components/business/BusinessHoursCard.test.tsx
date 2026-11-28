import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BusinessHoursCard, shiftProblem } from "./BusinessHoursCard";

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), can: vi.fn(() => true) }));
vi.mock("@/client/sdk.gen", () => ({
    getHoursApiV1BusinessesBusinessIdHoursGet: mocks.get,
    putHoursApiV1BusinessesBusinessIdHoursPut: mocks.put,
}));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: mocks.can }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const saved = { hours: { mon: "05:00-11:00,16:00-23:00", sun: "06:00-12:00", sat: "closed" }, holidays: [{ day: "2026-11-12", until: null, hours: "closed", note: "Diwali" }], timezone: "Asia/Kolkata" };

beforeEach(() => {
    vi.clearAllMocks();
    mocks.can.mockReturnValue(true);
    mocks.get.mockResolvedValue({ data: saved });
    mocks.put.mockImplementation(async ({ body }) => ({ data: { ...body, timezone: "Asia/Kolkata" } }));
});

describe("shift rules", () => {
    it("matches the server's rules", () => {
        expect(shiftProblem([{ start: "05:00", end: "11:00" }, { start: "16:00", end: "23:00" }])).toBeNull();
        expect(shiftProblem([{ start: "11:00", end: "05:00" }])).toMatch(/close after/);
        expect(shiftProblem([{ start: "05:00", end: "12:00" }, { start: "11:00", end: "14:00" }])).toMatch(/overlap/);
        expect(shiftProblem([{ start: "05:00", end: "" }])).toMatch(/both times/);
    });
});

describe("opening hours card", () => {
    it("shows the saved hours, shifts, closed days, unset days and holidays", async () => {
        render(<BusinessHoursCard businessId={7} />);
        expect(await screen.findByDisplayValue("16:00")).toBeTruthy(); // Monday's second shift
        expect(screen.getByText(/Asia\/Kolkata/)).toBeTruthy();
        expect(screen.getAllByText("Closed").length).toBeGreaterThanOrEqual(2); // Saturday and the Diwali holiday
        expect(screen.getAllByRole("button", { name: "Set hours" }).length).toBe(4); // tue..fri not set
        expect(screen.getByDisplayValue("Diwali")).toBeTruthy();
    });

    it("blocks saving overlapping shifts and saves valid hours exactly as the server expects", async () => {
        render(<BusinessHoursCard businessId={7} />);
        const opens = await screen.findByLabelText("Monday shift 2 opens");
        fireEvent.change(opens, { target: { value: "10:00" } });
        expect(await screen.findByText(/Monday: Two shifts overlap/)).toBeTruthy();
        expect((screen.getByRole("button", { name: "Save opening hours" }) as HTMLButtonElement).disabled).toBe(true);
        fireEvent.change(opens, { target: { value: "17:00" } });
        fireEvent.click(screen.getByRole("button", { name: "Save opening hours" }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        const body = mocks.put.mock.calls[0][0].body;
        expect(body.hours).toEqual({ mon: "05:00-11:00,17:00-23:00", sun: "06:00-12:00", sat: "closed" });
        expect(body.holidays).toEqual([{ day: "2026-11-12", until: null, hours: "closed", note: "Diwali" }]);
    });

    it("is read-only for a member who cannot manage settings", async () => {
        mocks.can.mockReturnValue(false);
        render(<BusinessHoursCard businessId={7} />);
        await screen.findByDisplayValue("16:00");
        expect(screen.queryByRole("button", { name: "Save opening hours" })).toBeNull();
        expect(screen.queryByRole("button", { name: /Add/ })).toBeNull();
        expect((screen.getByLabelText("Monday shift 1 opens") as HTMLInputElement).disabled).toBe(true);
    });

    it("shows the server's refusal instead of claiming success", async () => {
        mocks.put.mockResolvedValue({ error: { detail: "mon: Two shifts on the same day overlap" } });
        render(<BusinessHoursCard businessId={7} />);
        await screen.findByDisplayValue("16:00");
        fireEvent.click(screen.getByRole("button", { name: "Save opening hours" }));
        expect(await screen.findByText(/Two shifts on the same day overlap/)).toBeTruthy();
    });
});
