import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const install = vi.fn();
const reload = vi.fn();
let canSetUp = true;

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/client/sdk.gen", () => ({
    installTemplateApiV1CrmTemplatesTemplateKeyInstallPost: (o: unknown) => install(o),
}));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: () => canSetUp }) }));
vi.mock("@/lib/crm", async (importOriginal) => ({
    ...(await importOriginal<typeof import("@/lib/crm")>()),
    useCrmMeta: () => ({
        reload,
        meta: {
            templates: [
                { key: "gym", name: "Gym and fitness studio", description: "Members", version: 2, installed_version: 1, upgrade_available: true,
                  modules: ["gym_plans"], agent_operations: ["find_customer"], knowledge_guide: [{ section: "Plans" }], appointment_kinds: ["trial"] },
                { key: "real_estate", name: "Real estate", description: "Visits", version: 1, installed_version: null, upgrade_available: false,
                  modules: [], agent_operations: [], knowledge_guide: [], appointment_kinds: [] },
            ],
        },
    }),
}));

import { TemplatePicker } from "./TemplatePicker";

describe("template picker", () => {
    beforeEach(() => {
        canSetUp = true;
        install.mockReset();
        reload.mockReset();
    });

    it("shows installed versions and offers the upgrade", async () => {
        install.mockResolvedValue({ data: { added: { stages: 1, lead_sources: 0, custom_fields: 0 } } });
        render(<TemplatePicker />);
        expect(screen.getByText("Installed v1")).toBeTruthy();
        fireEvent.click(screen.getByRole("button", { name: "Upgrade" }));
        await waitFor(() => expect(reload).toHaveBeenCalled());
        expect(install).toHaveBeenCalledWith({ path: { template_key: "gym" } });
        expect(screen.getByRole("button", { name: "Install" })).toBeTruthy();
    });

    it("has no buttons for someone who cannot set up the CRM", () => {
        canSetUp = false;
        render(<TemplatePicker />);
        expect(screen.queryByRole("button")).toBeNull();
    });
});
