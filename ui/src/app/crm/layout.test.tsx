import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

let business = { ready: true, current: null as null | { id: number; name: string; template_key: string | null } };
let meta: unknown = null;

vi.mock("next/navigation", () => ({ usePathname: () => "/crm/gym/members" }));
vi.mock("@/context/BusinessContext", () => ({ useBusiness: () => ({ ...business, businesses: [], create: vi.fn() }) }));
const perms = vi.hoisted(() => ({ can: vi.fn((...perm: string[]) => perm.length >= 0) }));
vi.mock("@/context/PermissionsContext", () => ({ usePermissions: () => ({ can: perms.can }) }));
vi.mock("@/lib/crm", async (importOriginal) => ({ ...(await importOriginal<typeof import("@/lib/crm")>()), useCrmMeta: () => ({ meta, loading: false, reload: vi.fn() }) }));
vi.mock("@/components/business/NewBusinessDialog", () => ({ NewBusinessDialog: () => null }));

import CrmLayout from "./layout";

const gymMeta = {
    labels: { contacts: "Members" },
    templates: [
        { key: "gym", installed_version: 2, views: [{ label: "Dashboard", path: "/crm/gym" }, { label: "Members", path: "/crm/gym/members" }] },
        { key: "real_estate", installed_version: null, views: [{ label: "Properties", path: "/crm/estate/properties" }] },
    ],
};

describe("CRM layout", () => {
    beforeEach(() => {
        business = { ready: true, current: null };
        meta = null;
    });

    it("waits for the business list", () => {
        business = { ready: false, current: null };
        const { container } = render(<CrmLayout>page</CrmLayout>);
        expect(container.querySelector("[aria-busy]")).toBeTruthy();
        expect(screen.queryByText("page")).toBeNull();
    });

    it("asks for a first business instead of showing someone else's CRM", () => {
        render(<CrmLayout>page</CrmLayout>);
        expect(screen.getByText("Create your first business")).toBeTruthy();
        expect(screen.queryByText("page")).toBeNull();
    });

    it("shows only the pages of the template installed in this business", () => {
        business = { ready: true, current: { id: 1, name: "FitZone Gym", template_key: "gym" } };
        meta = gymMeta;
        render(<CrmLayout>page</CrmLayout>);
        expect(screen.getByText("FitZone Gym · Gym")).toBeTruthy();
        expect(screen.getByRole("link", { name: "Members", current: "page" })).toBeTruthy();
        expect(screen.queryByText("Properties")).toBeNull(); // real-estate pages are not offered in a gym
        expect(screen.getByRole("navigation", { name: "Gym pages" })).toBeTruthy();
        expect(screen.getByText("page")).toBeTruthy();
    });

    it("tells a member without a business to ask for access, with no create button", async () => {
        perms.can.mockImplementation((p: string) => p !== "settings.manage");
        business = { ready: true, current: null };
        render(<CrmLayout><p>secret</p></CrmLayout>);
        expect(await screen.findByText("No business shared with you yet")).toBeTruthy();
        expect(screen.queryByRole("button", { name: "Add business" })).toBeNull();
        expect(screen.queryByText("secret")).toBeNull();
        perms.can.mockImplementation(() => true);
    });

    it("hides the payments page from a role that cannot see payments", () => {
        perms.can.mockImplementation((p: string) => p !== "crm.payments.view");
        business = { ready: true, current: { id: 1, name: "FitZone Gym", template_key: "gym" } };
        meta = { ...gymMeta, templates: [{ ...gymMeta.templates[0], views: [...gymMeta.templates[0].views, { label: "Payments", path: "/crm/gym/payments" }] }] };
        render(<CrmLayout>page</CrmLayout>);
        expect(screen.getAllByRole("link", { name: "Members" }).length).toBeGreaterThan(0);
        expect(screen.queryByRole("link", { name: "Payments" })).toBeNull();
        perms.can.mockImplementation(() => true);
    });
});
