import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { FlagCallControl } from "./FlagCallControl";

const mocks = vi.hoisted(() => ({ flag: vi.fn() }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/client/sdk.gen", () => ({ flagWorkflowRunApiV1WorkflowWorkflowIdRunsRunIdFlagPut: mocks.flag }));

beforeEach(() => vi.clearAllMocks());

describe("FlagCallControl", () => {
    it("flags a call with a note", async () => {
        mocks.flag.mockResolvedValue({ data: { flagged: true } });
        render(<FlagCallControl workflowId={4} runId={9} />);

        fireEvent.click(screen.getByText("Flag this call"));
        fireEvent.change(screen.getByLabelText("What went wrong? (optional)"), { target: { value: "  asked twice " } });
        fireEvent.click(screen.getByText("Flag this call", { selector: "button" }));

        await waitFor(() => expect(mocks.flag).toHaveBeenCalled());
        expect(mocks.flag.mock.calls[0][0]).toEqual({
            path: { workflow_id: 4, run_id: 9 },
            body: { flagged: true, note: "asked twice" },
        });
        await screen.findByText("Flagged: asked twice");
    });

    it("starts flagged when the call already is, and can remove the flag", async () => {
        mocks.flag.mockResolvedValue({ data: { flagged: false } });
        render(<FlagCallControl workflowId={4} runId={9} initialFlag={{ note: "rude" }} />);

        screen.getByText("Flagged: rude");
        fireEvent.click(screen.getByText("Remove flag"));

        await waitFor(() => expect(mocks.flag.mock.calls[0][0].body).toEqual({ flagged: false, note: "" }));
        await screen.findByText("Flag this call");
    });

    it("stays unflagged and says so when saving fails", async () => {
        mocks.flag.mockResolvedValue({ error: { detail: "Workflow run not found" } });
        render(<FlagCallControl workflowId={4} runId={9} />);

        fireEvent.click(screen.getByText("Flag this call"));
        fireEvent.click(screen.getByText("Flag this call", { selector: "button" }));

        await waitFor(() => expect(mocks.flag).toHaveBeenCalled());
        await screen.findByLabelText("What went wrong? (optional)");
        expect(screen.queryByText(/^Flagged/)).toBeNull();
    });
});
