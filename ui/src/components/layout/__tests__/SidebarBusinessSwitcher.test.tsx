import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const select = vi.fn();
const push = vi.fn();
const refresh = vi.fn();
let pathname = "/crm/gym";
let state = {
    ready: true,
    current: { id: 1, name: "FitZone Gym", template_key: "gym" },
    businesses: [
        { id: 1, name: "FitZone Gym", template_key: "gym" },
        { id: 2, name: "Prime Estate", template_key: "real_estate" },
    ],
};

vi.mock("next/navigation", () => ({ usePathname: () => pathname, useRouter: () => ({ push, refresh }) }));
vi.mock("@/context/BusinessContext", () => ({ useBusiness: () => ({ ...state, select, create: vi.fn() }) }));
vi.mock("@/components/business/NewBusinessDialog", () => ({ NewBusinessDialog: ({ open }: { open: boolean }) => (open ? <div>new business form</div> : null) }));

// The menu's open/close behaviour belongs to the UI library; render its parts plainly.
vi.mock("@/components/ui/dropdown-menu", () => ({
    DropdownMenu: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DropdownMenuTrigger: ({ children }: { children: React.ReactNode }) => <>{children}</>,
    DropdownMenuContent: ({ children }: { children: React.ReactNode }) => <div role="menu">{children}</div>,
    DropdownMenuLabel: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
    DropdownMenuSeparator: () => <hr />,
    DropdownMenuItem: ({ children, onClick, asChild }: { children: React.ReactNode; onClick?: () => void; asChild?: boolean }) =>
        asChild ? <>{children}</> : <div role="menuitem" onClick={onClick}>{children}</div>,
}));

import { SidebarBusinessSwitcher } from "../SidebarBusinessSwitcher";

async function open() {}

describe("business switcher", () => {
    beforeEach(() => {
        select.mockReset();
        push.mockReset();
        refresh.mockReset();
        pathname = "/crm/gym";
    });

    it("names the business you are in", () => {
        render(<SidebarBusinessSwitcher />);
        const trigger = screen.getByRole("button", { name: "Switch business" });
        expect(trigger.textContent).toContain("FitZone Gym");
        expect(trigger.textContent).toContain("Gym");
    });

    it("moves a CRM page to the new business's own home", async () => {
        render(<SidebarBusinessSwitcher />);
        await open();
        fireEvent.click(await screen.findByText("Prime Estate"));
        expect(select).toHaveBeenCalledWith(2);
        expect(push).toHaveBeenCalledWith("/crm/estate");
    });

    it("refreshes instead of moving when you are on another page", async () => {
        pathname = "/files";
        render(<SidebarBusinessSwitcher />);
        await open();
        fireEvent.click(await screen.findByText("Prime Estate"));
        expect(select).toHaveBeenCalledWith(2);
        expect(refresh).toHaveBeenCalled();
        expect(push).not.toHaveBeenCalled();
    });

    it("does nothing when the current business is picked again", async () => {
        render(<SidebarBusinessSwitcher />);
        await open();
        const items = await screen.findAllByText("FitZone Gym");
        fireEvent.click(items[items.length - 1]);
        expect(select).not.toHaveBeenCalled();
    });

    it("offers adding a business", async () => {
        render(<SidebarBusinessSwitcher />);
        await open();
        fireEvent.click(await screen.findByText("Add new business"));
        expect(screen.getByText("new business form")).toBeTruthy();
    });

    it("shows a placeholder until the list has loaded", () => {
        state = { ...state, ready: false };
        const { container } = render(<SidebarBusinessSwitcher />);
        expect(container.querySelector("[aria-busy]")).toBeTruthy();
        state = { ...state, ready: true };
    });
});
