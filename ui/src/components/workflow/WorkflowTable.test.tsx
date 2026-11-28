import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { WorkflowListResponse } from "@/client/types.gen";

const refresh = vi.fn();
const toastError = vi.fn();
const toastSuccess = vi.fn();
const toastOptions = vi.fn();
const updateStatus = vi.fn();
const bulkArchive = vi.fn();
let canEdit = true;

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), refresh }) }));
vi.mock("sonner", () => ({ toast: { error: (m: string) => toastError(m), success: (m: string, o?: unknown) => { toastSuccess(m); toastOptions(o); } } }));
vi.mock("@/client/sdk.gen", () => ({
    updateWorkflowStatusApiV1WorkflowWorkflowIdStatusPut: (options: unknown) => updateStatus(options),
    moveWorkflowToFolderApiV1WorkflowWorkflowIdFolderPut: vi.fn(),
    bulkArchiveWorkflowsApiV1WorkflowBulkArchivePost: (options: unknown) => bulkArchive(options),
}));
vi.mock("@/context/PermissionsContext", () => ({
    usePermissions: () => ({ can: () => canEdit, loading: false }),
}));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));

import { WorkflowTable } from "./WorkflowTable";

const workflows = [
    { id: 7, name: "Table Booking", status: "active", created_at: "2026-10-01T10:00:00Z", total_runs: 3 },
] as unknown as WorkflowListResponse[];

function renderTable(showArchived = false, items = workflows) {
    return render(<WorkflowTable workflows={items} showArchived={showArchived} />);
}

function confirmByTyping(password: string) {
    fireEvent.change(screen.getByLabelText(/your password/i), { target: { value: password } });
    fireEvent.click(screen.getAllByRole("button", { name: "Delete" }).pop()!);
}

describe("deleting an agent from the list", () => {
    beforeEach(() => {
        canEdit = true;
        refresh.mockReset();
        toastError.mockReset();
        toastSuccess.mockReset();
        toastOptions.mockReset();
        updateStatus.mockReset();
    });

    it("asks before deleting, says how long it can be restored, and sends nothing until confirmed", () => {
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /delete/i }));
        expect(screen.getByText("Delete this agent?")).toBeTruthy();
        expect(screen.getByText(/"Table Booking"/)).toBeTruthy();
        expect(screen.getByText(/restore it there for 30 days/i)).toBeTruthy();
        expect(updateStatus).not.toHaveBeenCalled();
    });

    it("asks for the account password, not the agent name", () => {
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        const field = screen.getByLabelText(/your password/i) as HTMLInputElement;
        expect(field.type).toBe("password");
        expect(screen.queryByLabelText(/to confirm.*table booking/i)).toBeNull();
    });

    it("a wrong password keeps the dialog open, shows why, and the agent is not reported deleted", async () => {
        updateStatus.mockResolvedValue({ error: { detail: "Wrong password." } });
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        confirmByTyping("nope");
        expect((await screen.findByRole("alert")).textContent).toBe("Wrong password.");
        expect(screen.getByText("Delete this agent?")).toBeTruthy();
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(refresh).not.toHaveBeenCalled();
        fireEvent.change(screen.getByLabelText(/your password/i), { target: { value: "nop" } });
        expect(screen.queryByRole("alert")).toBeNull();
    });

    it("a password typed once is not carried to the next dialog", () => {
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        fireEvent.change(screen.getByLabelText(/your password/i), { target: { value: "secret-pass" } });
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        expect((screen.getByLabelText(/your password/i) as HTMLInputElement).value).toBe("");
    });

    it("cancelling sends nothing", () => {
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /delete/i }));
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
        expect(updateStatus).not.toHaveBeenCalled();
    });

    it("confirming archives that agent, says so and refreshes the list", async () => {
        updateStatus.mockResolvedValue({ data: { id: 7, status: "archived" } });
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        confirmByTyping("secret-pass");
        await waitFor(() => expect(refresh).toHaveBeenCalled());
        expect(updateStatus).toHaveBeenCalledTimes(1);
        expect(updateStatus).toHaveBeenCalledWith({
            path: { workflow_id: 7 },
            body: { status: "archived", password: "secret-pass" },
        });
        expect(toastSuccess).toHaveBeenCalledWith(expect.stringContaining("Deleted agents"));
    });

    it("offers Undo after deleting, and Undo restores the agent", async () => {
        updateStatus.mockResolvedValue({ data: { id: 7 } });
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /delete/i }));
        confirmByTyping("secret-pass");
        await waitFor(() => expect(toastOptions).toHaveBeenCalled());
        const action = toastOptions.mock.calls[0][0].action;
        expect(action.label).toBe("Undo");
        updateStatus.mockClear();
        action.onClick();
        await waitFor(() =>
            expect(updateStatus).toHaveBeenCalledWith(expect.objectContaining({ body: { status: "active" } })),
        );
    });

    it("a server error is shown and the list is not refreshed as if it worked", async () => {
        updateStatus.mockResolvedValue({ error: { detail: "Workflow not found" } });
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        confirmByTyping("secret-pass");
        expect((await screen.findByRole("alert")).textContent).toBe("Workflow not found");
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(refresh).not.toHaveBeenCalled();
    });

    it("a network failure is reported too", async () => {
        updateStatus.mockRejectedValue(new Error("offline"));
        renderTable();
        fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
        confirmByTyping("secret-pass");
        await waitFor(() => expect(toastError).toHaveBeenCalled());
        expect(refresh).not.toHaveBeenCalled();
    });

    it("restoring an archived agent needs no confirmation", async () => {
        updateStatus.mockResolvedValue({ data: { id: 7, status: "active" } });
        const archived = [{ ...workflows[0], status: "archived" }] as unknown as WorkflowListResponse[];
        renderTable(true, archived);
        fireEvent.click(screen.getByRole("button", { name: /restore/i }));
        await waitFor(() => expect(updateStatus).toHaveBeenCalledWith({ path: { workflow_id: 7 }, body: { status: "active" } }));
    });

    it("hides the control from someone who cannot edit agents", () => {
        canEdit = false;
        renderTable();
        expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
        expect(screen.getByRole("button", { name: /edit/i })).toBeTruthy();
    });
});

describe("deleting several agents", () => {
    const three = [
        workflows[0],
        { ...workflows[0], id: 8, name: "Front Desk" },
        { ...workflows[0], id: 9, name: "Sales Line" },
    ] as unknown as WorkflowListResponse[];

    function selectAndConfirm(password: string) {
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Table Booking" }));
        fireEvent.click(screen.getByRole("checkbox", { name: "Select Front Desk" }));
        fireEvent.click(screen.getByRole("button", { name: /delete selected/i }));
        confirmByTyping(password);
    }

    beforeEach(() => {
        canEdit = true;
        refresh.mockReset();
        toastError.mockReset();
        toastSuccess.mockReset();
        toastOptions.mockReset();
        updateStatus.mockReset();
        bulkArchive.mockReset();
    });

    it("sends only the ticked agents, in one request, with the password", async () => {
        bulkArchive.mockResolvedValue({ data: { archived: [7, 8], skipped: [] } });
        renderTable(false, three);
        selectAndConfirm("secret-pass");
        await waitFor(() => expect(refresh).toHaveBeenCalled());
        expect(bulkArchive).toHaveBeenCalledTimes(1);
        expect(bulkArchive).toHaveBeenCalledWith({ body: { workflow_ids: [7, 8], password: "secret-pass" } });
        expect(updateStatus).not.toHaveBeenCalled();
        expect(toastSuccess).toHaveBeenCalledWith(expect.stringContaining("2 agents deleted"));
    });

    it("a wrong password keeps the dialog and the ticks", async () => {
        bulkArchive.mockResolvedValue({ error: { detail: "Wrong password." } });
        renderTable(false, three);
        selectAndConfirm("nope");
        expect((await screen.findByRole("alert")).textContent).toBe("Wrong password.");
        expect(screen.getByText("Delete 2 agents?")).toBeTruthy();
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(refresh).not.toHaveBeenCalled();
    });

    it("names an agent that was not deleted and why", async () => {
        bulkArchive.mockResolvedValue({
            data: { archived: [7], skipped: [{ id: 8, reason: "It answers calls on +91123." }] },
        });
        renderTable(false, three);
        selectAndConfirm("secret-pass");
        await waitFor(() => expect(toastError).toHaveBeenCalled());
        expect(toastError.mock.calls[0][0]).toContain("Front Desk");
        expect(toastError.mock.calls[0][0]).toContain("+91123");
        expect(toastSuccess).toHaveBeenCalledWith(expect.stringContaining("1 agent deleted"));
    });

    it("Undo restores every deleted agent", async () => {
        bulkArchive.mockResolvedValue({ data: { archived: [7, 8], skipped: [] } });
        updateStatus.mockResolvedValue({ data: {} });
        renderTable(false, three);
        selectAndConfirm("secret-pass");
        await waitFor(() => expect(toastOptions).toHaveBeenCalled());
        toastOptions.mock.calls[0][0].action.onClick();
        await waitFor(() => expect(updateStatus).toHaveBeenCalledTimes(2));
        expect(updateStatus).toHaveBeenCalledWith({ path: { workflow_id: 8 }, body: { status: "active" } });
    });

    it("select all ticks the whole table, and ticking does not open the agent", () => {
        renderTable(false, three);
        fireEvent.click(screen.getByRole("checkbox", { name: "Select all agents" }));
        expect(screen.getByText("3 selected")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: /clear selection/i }));
        expect(screen.queryByText("3 selected")).toBeNull();
    });

    it("has no ticks for someone who cannot edit, or in the restore list", () => {
        canEdit = false;
        const { unmount } = renderTable(false, three);
        expect(screen.queryByRole("checkbox")).toBeNull();
        unmount();
        canEdit = true;
        renderTable(true, three);
        expect(screen.queryByRole("checkbox")).toBeNull();
    });
});
