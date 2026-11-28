import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import OverviewPage from "./page";

const mocks = vi.hoisted(() => ({ list: vi.fn() }));
vi.mock("next/link", () => ({ default: ({ children }: { children: React.ReactNode }) => <a>{children}</a> }));
vi.mock("@/client/sdk.gen", () => ({ getWorkflowsApiV1WorkflowFetchGet: mocks.list }));
vi.mock("@/app/workflow/[workflowId]/components/WorkflowTesterPanel", () => ({
    WorkflowTesterPanel: ({ workflowId }: { workflowId: number }) => <div>tester for agent {workflowId}</div>,
}));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ loading: false, user: { id: "u1", displayName: "Asha K" } }) }));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ accountType: "business", loading: false }) }));
vi.mock("@/components/billing/WalletCard", () => ({ WalletCard: () => null }));
vi.mock("@/components/business/SetupChecklist", () => ({ SetupChecklist: () => <div>checklist</div> }));
vi.mock("@/components/business/AgentHealth", () => ({ AgentHealth: () => null }));
vi.mock("@/components/business/BusinessStats", () => ({ BusinessStats: () => <div>stats</div> }));

beforeEach(() => vi.clearAllMocks());

describe("business overview", () => {
    it("offers setup, and no stats, before there is an agent", async () => {
        mocks.list.mockResolvedValue({ data: [] });
        render(<OverviewPage />);
        await screen.findByText("Set up my agent");
        expect(screen.queryByText("stats")).toBeNull();
        expect(screen.queryByText("Test my agent")).toBeNull();
    });

    it("opens the tester for the first agent", async () => {
        mocks.list.mockResolvedValue({ data: [{ id: 12 }, { id: 13 }] });
        render(<OverviewPage />);
        expect(screen.queryByText("tester for agent 12")).toBeNull();
        fireEvent.click(await screen.findByText("Test my agent"));
        await screen.findByText("tester for agent 12");
        expect(screen.getByText("stats")).toBeTruthy();
    });
});
