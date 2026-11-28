import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AgentHealth } from "./AgentHealth";

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("next/link", () => ({
    default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock("@/client/sdk.gen", () => ({ getHealthApiV1OnboardingHealthGet: mocks.get }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ loading: false, user: { id: "u1" } }) }));

beforeEach(() => vi.clearAllMocks());

describe("AgentHealth", () => {
    it("lists each problem with a link to fix it", async () => {
        mocks.get.mockResolvedValue({
            data: {
                ok: false,
                problems: [
                    { key: "wallet_empty", message: "Your wallet is empty.", href: "/billing" },
                    { key: "agent_off", message: "The agent for +918012345678 is switched off.", href: "/telephony-configurations" },
                ],
            },
        });
        render(<AgentHealth />);

        await screen.findByText("Callers cannot reach your agent right now");
        expect(screen.getByText(/Your wallet is empty/)).toBeTruthy();
        const links = screen.getAllByText("Fix this").map((a) => a.getAttribute("href"));
        expect(links).toEqual(["/billing", "/telephony-configurations"]);
        expect(screen.getByRole("alert")).toBeTruthy();
    });

    it("shows nothing when all is well, and when the check cannot run", async () => {
        mocks.get.mockResolvedValue({ data: { ok: true, problems: [] } });
        const { container, unmount } = render(<AgentHealth />);
        await vi.waitFor(() => expect(mocks.get).toHaveBeenCalled());
        expect(container.textContent).toBe("");
        unmount();

        mocks.get.mockResolvedValue({ error: { detail: "boom" } });
        const second = render(<AgentHealth />);
        await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
        expect(second.container.textContent).toBe("");
    });
});
