import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const list = vi.fn();
const setStatus = vi.fn();
const toastError = vi.fn();
const toastSuccess = vi.fn();
let canEdit = true;

vi.mock("sonner", () => ({ toast: { error: (m: string) => toastError(m), success: (m: string) => toastSuccess(m) } }));
vi.mock("@/client/sdk.gen", () => ({
    getWorkflowsApiV1WorkflowFetchGet: (options: unknown) => list(options),
    updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut: (options: unknown) => setStatus(options),
}));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: () => canEdit, loading: false }) }));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));

import { daysLeft, DeletedAgentsSection } from "./DeletedAgentsSection";

const agent = (over = {}) => ({
    id: 4,
    name: "Old agent",
    status: "archived",
    created_at: "2026-01-01T00:00:00Z",
    total_runs: 2,
    archived_at: "2026-10-01T08:00:00Z",
    purge_at: "2026-10-31T08:00:00Z",
    ...over,
});

describe("daysLeft", () => {
    const now = new Date("2026-10-20T08:00:00Z").getTime();
    it("counts whole days up to the removal date", () => {
        expect(daysLeft("2026-10-31T08:00:00Z", now)).toBe(11);
        expect(daysLeft("2026-10-21T07:00:00Z", now)).toBe(1);
    });
    it("is 0 once due and null when there is no date", () => {
        expect(daysLeft("2026-10-01T00:00:00Z", now)).toBe(0);
        expect(daysLeft(null, now)).toBeNull();
        expect(daysLeft("not a date", now)).toBeNull();
    });
});

describe("Deleted agents in Settings", () => {
    beforeEach(() => {
        canEdit = true;
        [list, setStatus, toastError, toastSuccess].forEach((m) => m.mockReset());
    });

    it("asks only for deleted agents and shows each one with its removal date", async () => {
        list.mockResolvedValue({ data: [agent()] });
        render(<DeletedAgentsSection />);
        expect(await screen.findByText("Old agent")).toBeTruthy();
        expect(list).toHaveBeenCalledWith({ query: { status: "archived" } });
        expect(screen.getByText(/Removed for good on/)).toBeTruthy();
        expect(screen.getByText(/days? left|due now/)).toBeTruthy();
    });

    it("shows an empty state, not an error, when nothing is deleted", async () => {
        list.mockResolvedValue({ data: [] });
        render(<DeletedAgentsSection />);
        expect(await screen.findByText("No deleted agents.")).toBeTruthy();
    });

    it("restores an agent, confirms it and reloads the list", async () => {
        list.mockResolvedValueOnce({ data: [agent()] }).mockResolvedValueOnce({ data: [] });
        setStatus.mockResolvedValue({ data: { id: 4, status: "active" } });
        render(<DeletedAgentsSection />);
        fireEvent.click(await screen.findByRole("button", { name: /restore/i }));
        await waitFor(() => expect(setStatus).toHaveBeenCalledWith({ path: { workflow_id: 4 }, body: { status: "active" } }));
        await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
        expect(await screen.findByText("No deleted agents.")).toBeTruthy();
        expect(list).toHaveBeenCalledTimes(2);
    });

    it("a failed restore says why and keeps the agent listed", async () => {
        list.mockResolvedValue({ data: [agent()] });
        setStatus.mockResolvedValue({ error: { detail: "Workflow with ID 4 not found" } });
        render(<DeletedAgentsSection />);
        fireEvent.click(await screen.findByRole("button", { name: /restore/i }));
        await waitFor(() => expect(toastError).toHaveBeenCalledWith("Workflow with ID 4 not found"));
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(screen.getByText("Old agent")).toBeTruthy();
        expect((screen.getByRole("button", { name: /restore/i }) as HTMLButtonElement).disabled).toBe(false);
    });

    it("a failed load offers to try again instead of showing a fake empty list", async () => {
        list.mockResolvedValueOnce({ error: { detail: "boom" } }).mockResolvedValueOnce({ data: [agent()] });
        render(<DeletedAgentsSection />);
        expect(await screen.findByRole("alert")).toBeTruthy();
        expect(screen.queryByText("No deleted agents.")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: /try again/i }));
        expect(await screen.findByText("Old agent")).toBeTruthy();
    });

    it("lists the agents but offers no restore to someone who cannot edit agents", async () => {
        canEdit = false;
        list.mockResolvedValue({ data: [agent()] });
        render(<DeletedAgentsSection />);
        expect(await screen.findByText("Old agent")).toBeTruthy();
        expect(screen.queryByRole("button", { name: /restore/i })).toBeNull();
    });
});
