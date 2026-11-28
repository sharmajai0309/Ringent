import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const listConnections = vi.fn();
const authorize = vi.fn();
const listJobs = vi.fn();
const retry = vi.fn();

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));
vi.mock("@/client/sdk.gen", () => ({
    listConnectionsApiV1CrmConnectionsGet: () => listConnections(),
    authorizeZohoApiV1CrmConnectionsZohoAuthorizePost: (o: unknown) => authorize(o),
    listSyncJobsApiV1CrmSyncJobsGet: () => listJobs(),
    retrySyncJobApiV1CrmSyncJobsJobIdRetryPost: (o: unknown) => retry(o),
    getMappingsApiV1CrmConnectionsConnectionIdMappingsGet: () => Promise.resolve({ data: { mappings: [], is_default: true, local_fields: ["name"] } }),
    disconnectApiV1CrmConnectionsConnectionIdDelete: vi.fn(),
    queueAllContactsApiV1CrmConnectionsConnectionIdSyncContactsPost: vi.fn(),
    setMappingsApiV1CrmConnectionsConnectionIdMappingsPut: vi.fn(),
    testConnectionApiV1CrmConnectionsConnectionIdTestPost: vi.fn(),
    updateConnectionApiV1CrmConnectionsConnectionIdPatch: vi.fn(),
}));

import IntegrationsPage from "./page";

const job = { id: 9, connection_id: 1, record_type: "contact", local_id: 4, operation: "upsert_contact", status: "conflict",
    attempts: 1, last_error: "Changed in Zoho since the last sync", created_at: "2026-11-01T10:00:00Z" };

describe("integrations", () => {
    beforeEach(() => {
        listConnections.mockReset();
        listJobs.mockResolvedValue({ data: { items: [], total: 0 } });
    });

    it("says when the server has no Zoho app, with no dead Connect button", async () => {
        listConnections.mockResolvedValue({ data: { connections: [], zoho_configured: false, counts: {} } });
        render(<IntegrationsPage />);
        expect(await screen.findByText(/isn't set up on this Ringent server/)).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Connect Zoho" })).toBeNull();
    });

    it("starts the Zoho sign-in with the chosen mode", async () => {
        listConnections.mockResolvedValue({ data: { connections: [], zoho_configured: true, counts: {} } });
        authorize.mockResolvedValue({ error: { detail: "nope" } });
        render(<IntegrationsPage />);
        fireEvent.click(await screen.findByRole("button", { name: "Connect Zoho" }));
        await waitFor(() => expect(authorize).toHaveBeenCalledWith({ body: { mode: "hybrid" } }));
    });

    it("shows a conflict and lets the owner choose which version wins", async () => {
        listConnections.mockResolvedValue({ data: { connections: [], zoho_configured: true, counts: {} } });
        listJobs.mockResolvedValue({ data: { items: [job], total: 1 } });
        retry.mockResolvedValue({ data: job });
        render(<IntegrationsPage />);
        expect(await screen.findByText(/Changed in Zoho/)).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Keep Zoho's" }));
        await waitFor(() => expect(retry).toHaveBeenCalledWith({ path: { job_id: 9 }, body: { resolution: "keep_external" } }));
    });
});
