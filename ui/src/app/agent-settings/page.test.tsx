import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import AgentSettingsPage from "./page";

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/client/sdk.gen", () => ({
    checkFactConflictsApiV1KnowledgeBaseCheckConflictsPost: async () => ({ data: { checked: true, conflicts: [] } }),
    listDocumentsApiV1KnowledgeBaseDocumentsGet: async () => ({ data: { documents: [] } }),
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost: async () => ({}),
    getSmbAgentApiV1OnboardingSmbAgentGet: mocks.get,
    updateSmbAgentApiV1OnboardingSmbAgentWorkflowIdPut: mocks.put,
}));
vi.mock("@/lib/auth", () => ({
    useAuth: () => ({ loading: false, user: { id: "u1" }, getAccessToken: async () => "t" }),
}));

const saved = {
    workflow_id: 7,
    workflow_name: "Glow Salon - booking (inbound)",
    settings: {
        business_name: "Glow Salon",
        business_type: "salon",
        language: "en",
        agent_gender: "female",
        agent_name: "Riya",
        details: "Free parking",
        faqs: [{ question: "Do you take cards?", answer: "Yes, cards and UPI." }],
        owner_email: "o@example.com",
        owner_phone: "",
        max_call_minutes: 10,
        reply_speed: "patient",
        hours: { days: [0, 1], open_time: "09:00", close_time: "17:00", closed_dates: ["2026-12-25"], timezone: "Asia/Kolkata" },
    },
};

beforeEach(() => vi.clearAllMocks());

describe("agent settings", () => {
    it("sends the call length and reply speed it loaded, and keeps a custom value as null", async () => {
        mocks.get.mockResolvedValue({ data: saved });
        mocks.put.mockResolvedValue({ data: saved });
        const first = render(<AgentSettingsPage />);
        fireEvent.change(await screen.findByLabelText("Agent's name (optional)"), { target: { value: "Maya" } });
        fireEvent.click(await screen.findByText("Save changes"));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body).toMatchObject({ max_call_minutes: 10, reply_speed: "patient" });

        first.unmount();
        vi.clearAllMocks();
        mocks.get.mockResolvedValue({
            data: { ...saved, settings: { ...saved.settings, max_call_minutes: null, reply_speed: null } },
        });
        mocks.put.mockResolvedValue({ data: saved });
        const { unmount } = render(<AgentSettingsPage />);
        fireEvent.change(await screen.findByLabelText("Agent's name (optional)"), { target: { value: "Maya" } });
        fireEvent.click(await screen.findByText("Save changes"));
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body).toMatchObject({ max_call_minutes: null, reply_speed: null });
        unmount();
    });

    it("warns about a new language, and not about Hindi", async () => {
        mocks.get.mockResolvedValue({ data: { ...saved, settings: { ...saved.settings, language: "ta" } } });
        const { unmount } = render(<AgentSettingsPage />);
        await screen.findByText(/This language is new/);
        unmount();

        mocks.get.mockResolvedValue({ data: { ...saved, settings: { ...saved.settings, language: "hi" } } });
        render(<AgentSettingsPage />);
        await screen.findByLabelText("Business name");
        expect(screen.queryByText(/This language is new/)).toBeNull();
    });

    it("edits, adds and drops questions", async () => {
        mocks.get.mockResolvedValue({ data: saved });
        mocks.put.mockResolvedValue({ data: saved });
        render(<AgentSettingsPage />);

        expect(((await screen.findByLabelText("Question 1")) as HTMLInputElement).value).toBe("Do you take cards?");
        fireEvent.click(screen.getByText("Add a question"));
        const save = screen.getByText("Save changes") as HTMLButtonElement;

        // an empty extra row is fine, a half-filled one is not
        expect(save.disabled).toBe(false);
        fireEvent.change(screen.getByLabelText("Question 2"), { target: { value: "Parking?" } });
        expect(save.disabled).toBe(true);
        fireEvent.change(screen.getByLabelText("Answer 2"), { target: { value: "Free, at the back." } });
        expect(save.disabled).toBe(false);

        fireEvent.click(screen.getByText("Remove question 1"));
        fireEvent.click(save);
        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        expect(mocks.put.mock.calls[0][0].body.faqs).toEqual([{ question: "Parking?", answer: "Free, at the back." }]);
    });

    it("shows what was saved and sends the changes", async () => {
        mocks.get.mockResolvedValue({ data: saved });
        mocks.put.mockResolvedValue({ data: saved });
        render(<AgentSettingsPage />);

        const name = (await screen.findByLabelText("Business name")) as HTMLInputElement;
        expect(name.value).toBe("Glow Salon");
        expect((screen.getByLabelText("Closed on these dates (optional)") as HTMLInputElement).value).toBe("2026-12-25");

        fireEvent.change(screen.getByLabelText("Agent's name (optional)"), { target: { value: "Maya" } });
        fireEvent.change(screen.getByLabelText("Your phone number (put callers through to you)"), {
            target: { value: "98765 43210" },
        });
        fireEvent.click(screen.getByText("Save changes"));

        await waitFor(() => expect(mocks.put).toHaveBeenCalled());
        const call = mocks.put.mock.calls[0][0];
        expect(call.path).toEqual({ workflow_id: 7 });
        expect(call.body).toMatchObject({
            agent_name: "Maya",
            owner_phone: "98765 43210",
            hours: { days: [0, 1], open_time: "09:00", close_time: "17:00", closed_dates: ["2026-12-25"] },
        });
    });

    it("blocks saving a bad email or an empty name", async () => {
        mocks.get.mockResolvedValue({ data: saved });
        render(<AgentSettingsPage />);
        fireEvent.change(await screen.findByLabelText("Email me every booking and message"), { target: { value: "nope" } });
        const save = screen.getByText("Save changes") as HTMLButtonElement;
        expect(save.disabled).toBe(true);
        fireEvent.change(screen.getByLabelText("Email me every booking and message"), { target: { value: "" } });
        expect(save.disabled).toBe(false);
        fireEvent.change(screen.getByLabelText("Business name"), { target: { value: "  " } });
        expect(save.disabled).toBe(true);
    });

    it("shows the save bar only after a change, and Discard puts the form back", async () => {
        mocks.get.mockResolvedValue({ data: saved });
        render(<AgentSettingsPage />);
        const name = (await screen.findByLabelText("Agent's name (optional)")) as HTMLInputElement;
        expect(screen.queryByText("Unsaved changes")).toBeNull();
        const before = name.value;
        fireEvent.change(name, { target: { value: "Maya" } });
        expect(screen.getByText("Unsaved changes")).toBeTruthy();
        fireEvent.click(screen.getByText("Discard"));
        expect(name.value).toBe(before);
        expect(screen.queryByText("Unsaved changes")).toBeNull();
    });

    it("points to Quick setup when there is no ready-made agent", async () => {
        mocks.get.mockResolvedValue({ error: { detail: "No ready-made agent found" } });
        render(<AgentSettingsPage />);
        await screen.findByText("Go to Quick setup");
        expect(screen.queryByText("Save changes")).toBeNull();
    });
});
