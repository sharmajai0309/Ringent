import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentEssentials } from "./AgentEssentials";

const mocks = vi.hoisted(() => ({ check: vi.fn(), get: vi.fn(), put: vi.fn(), list: vi.fn(), success: vi.fn(), error: vi.fn() }));
vi.mock("@/client/sdk.gen", () => ({
    getAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdGet: mocks.get,
    putAgentEssentialsApiV1OnboardingAgentEssentialsWorkflowIdPut: mocks.put,
    listDocumentsApiV1KnowledgeBaseDocumentsGet: mocks.list,
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost: vi.fn(),
    checkFactConflictsApiV1KnowledgeBaseCheckConflictsPost: mocks.check,
}));
vi.mock("sonner", () => ({ toast: { success: mocks.success, error: mocks.error } }));

const essentials = (over = {}) => ({
    language: "hi", agent_gender: "female", voice: null, reply_speed: "fast", max_call_minutes: 5,
    document_uuids: [], owner_email: "", owner_phone: "", managed: true, generated: false, has_calendar: false, ...over,
});

beforeEach(() => {
    vi.clearAllMocks();
    mocks.list.mockResolvedValue({ data: { documents: [] } });
    mocks.get.mockResolvedValue({ data: essentials() });
    mocks.put.mockResolvedValue({ data: essentials() });
    mocks.check.mockResolvedValue({ data: { checked: true, conflicts: [] } });
});

describe("AgentEssentials", () => {
    it("saves the choices and reloads the page's sections", async () => {
        const onSaved = vi.fn();
        render(<AgentEssentials workflowId={7} onSaved={onSaved} />);
        fireEvent.change(await screen.findByLabelText(/Email each call/), { target: { value: "o@x.co" } });
        fireEvent.click(screen.getByRole("button", { name: "Save essentials" }));
        await waitFor(() => expect(onSaved).toHaveBeenCalled());
        const call = mocks.put.mock.calls[0][0];
        expect(call.path.workflow_id).toBe(7);
        expect(call.body).toMatchObject({ language: "hi", reply_speed: "fast", max_call_minutes: 5, owner_email: "o@x.co", calendar: null });
        expect(mocks.success.mock.calls[0][0]).toContain("Publish");
    });

    it("sends a custom timing as null so the seconds set below stay", async () => {
        mocks.get.mockResolvedValue({ data: essentials({ reply_speed: null, max_call_minutes: null, language: null }) });
        render(<AgentEssentials workflowId={7} onSaved={vi.fn()} />);
        fireEvent.click(await screen.findByRole("button", { name: "Save essentials" }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body).toMatchObject({ reply_speed: null, max_call_minutes: null, language: null });
    });

    it("checks the agent's text first, and a conflict stops the save until the owner decides", async () => {
        mocks.check.mockResolvedValue({
            data: { checked: true, conflicts: [{ topic: "Owner phone", first: "Form: 1", second: "Prompt: 2" }] },
        });
        render(<AgentEssentials workflowId={7} onSaved={vi.fn()} />);
        fireEvent.click(await screen.findByRole("button", { name: "Save essentials" }));
        expect((await screen.findByRole("alert")).textContent).toContain("Owner phone");
        expect(mocks.check.mock.calls[0][0].body.workflow_id).toBe(7);
        expect(mocks.put).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole("radio", { name: "Form: 1" }));
        fireEvent.click(screen.getByRole("button", { name: "Use my answers" }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body.confirmed_facts).toEqual(["Owner phone: 1"]);
    });

    it("the calculator switch is sent", async () => {
        render(<AgentEssentials workflowId={7} onSaved={vi.fn()} />);
        fireEvent.click(await screen.findByLabelText(/Work out totals/));
        fireEvent.click(screen.getByRole("button", { name: "Save essentials" }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body.calculator).toBe(true);
    });

    it("a Quick setup agent points to its Edit agent page", async () => {
        mocks.get.mockResolvedValue({ data: essentials({ generated: true }) });
        render(<AgentEssentials workflowId={7} onSaved={vi.fn()} />);
        expect((await screen.findByRole("link", { name: /Edit agent page/ })).getAttribute("href")).toBe("/agent-settings");
        expect(screen.queryByRole("button", { name: "Save essentials" })).toBeNull();
    });

    it("own-key organizations do not see the managed voices", async () => {
        mocks.get.mockResolvedValue({ data: essentials({ managed: false }) });
        render(<AgentEssentials workflowId={7} onSaved={vi.fn()} />);
        expect(await screen.findByText(/uses its own AI keys/)).toBeTruthy();
        expect(screen.queryByLabelText(/Language it speaks/)).toBeNull();
    });

    it("a saved calendar can be removed, a failed save says why and does not reload", async () => {
        mocks.get.mockResolvedValue({ data: essentials({ has_calendar: true }) });
        mocks.put.mockResolvedValue({ error: { detail: "nope" } });
        const onSaved = vi.fn();
        render(<AgentEssentials workflowId={7} onSaved={onSaved} />);
        fireEvent.click(await screen.findByRole("button", { name: "Remove the calendar" }));
        await waitFor(() => expect(mocks.error).toHaveBeenCalledWith("nope"));
        expect(mocks.put.mock.calls[0][0].body.remove_calendar).toBe(true);
        expect(onSaved).not.toHaveBeenCalled();
    });
});
