import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import BusinessConnectionsPage from "./page";

const mocks = vi.hoisted(() => ({ conn: vi.fn(), connect: vi.fn(), unassigned: vi.fn(), assign: vi.fn(), can: vi.fn((..._p: string[]) => _p.length > 0) }));
vi.mock("next/navigation", () => ({ useParams: () => ({ businessId: "5" }) }));
vi.mock("@/client/sdk.gen", () => ({
    businessConnectionsApiV1BusinessesBusinessIdConnectionsGet: mocks.conn,
    connectAgentResourceApiV1BusinessesBusinessIdAgentsAgentIdConnectPost: mocks.connect,
    unassignedResourcesApiV1BusinessesBusinessIdUnassignedGet: mocks.unassigned,
    assignResourceApiV1BusinessesBusinessIdResourcesPost: mocks.assign,
}));
vi.mock("@/components/business/BusinessHoursCard", () => ({ BusinessHoursCard: () => null }));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: mocks.can }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

const agent = {
    id: 11, name: "FitZone - assistant", status: "active", direction: "none", numbers: [],
    crm: { native: { status: "not_connected", detail: "This agent has no CRM tool." }, external: null, disabled_tools: [] },
    knowledge: [], other_knowledge_items: 0, runs: 10, last_activity: null,
};
const data = {
    business: { id: 5, name: "FitZone Fitness Club", template_key: "gym" },
    crm: { native: { status: "connected", template: "gym" }, external: { status: "not_connected" } },
    agents: [agent],
    numbers: [{ id: 21, address: "+918000000101", label: null, provider: "plivo", active: true, inbound_agent: null, inbound_agent_id: null, caller_id: false, status: "configuration_required" }],
    knowledge: [{ id: 31, name: "Gym FAQ", documents: 3, agents: [] }],
    unassigned: { agents: 0, phone_numbers: 1, knowledge_collections: 0 },
};

beforeEach(() => {
    vi.clearAllMocks();
    mocks.can.mockImplementation(() => true);
    mocks.conn.mockResolvedValue({ data });
    mocks.unassigned.mockResolvedValue({ data: { agent: [], phone_number: [{ id: 22, name: "+918000000102" }], knowledge_collection: [] } });
    mocks.connect.mockResolvedValue({ data: { action: "crm", connect: true } });
});

describe("business page agent card", () => {
    it("turns on the CRM for an agent from its card", async () => {
        render(<BusinessConnectionsPage />);
        fireEvent.click(await screen.findByRole("button", { name: /Turn on CRM for this agent/ }));
        await waitFor(() => expect(mocks.connect).toHaveBeenCalledWith({ path: { business_id: 5, agent_id: 11 }, body: { action: "crm", connect: true } }));
    });

    it("offers this business's numbers and numbers in no business, and connects the chosen one", async () => {
        mocks.connect.mockResolvedValue({ data: { action: "number", connect: true, provider_sync: { ok: true, message: null } } });
        render(<BusinessConnectionsPage />);
        fireEvent.click(await screen.findByRole("button", { name: /Connect a number/ }));
        const dialog = await screen.findByRole("dialog");
        const select = within(dialog).getByLabelText("Phone number") as HTMLSelectElement;
        await waitFor(() => expect(select.options.length).toBe(3));
        expect([...select.options].map((o) => o.textContent)).toEqual(["Choose…", "+918000000101", "+918000000102 (not in a business yet)"]);
        fireEvent.change(select, { target: { value: "22" } });
        fireEvent.click(within(dialog).getByRole("button", { name: "Connect" }));
        await waitFor(() => expect(mocks.connect).toHaveBeenCalledWith({ path: { business_id: 5, agent_id: 11 }, body: { action: "number", phone_number_id: 22 } }));
    });

    it("attaches a knowledge collection", async () => {
        render(<BusinessConnectionsPage />);
        fireEvent.click(await screen.findByRole("button", { name: /Attach knowledge/ }));
        const dialog = await screen.findByRole("dialog");
        fireEvent.change(within(dialog).getByLabelText("Knowledge collection"), { target: { value: "31" } });
        fireEvent.click(within(dialog).getByRole("button", { name: "Connect" }));
        await waitFor(() => expect(mocks.connect).toHaveBeenCalledWith({ path: { business_id: 5, agent_id: 11 }, body: { action: "knowledge", collection_id: 31 } }));
    });

    it("shows no connect buttons to a member who cannot edit agents", async () => {
        mocks.can.mockImplementation(() => false);
        render(<BusinessConnectionsPage />);
        await screen.findByText("FitZone - assistant");
        expect(screen.queryByRole("button", { name: /Turn on CRM/ })).toBeNull();
        expect(screen.queryByRole("button", { name: /Connect a number/ })).toBeNull();
        expect(screen.queryByRole("button", { name: /Attach knowledge/ })).toBeNull();
    });
});
