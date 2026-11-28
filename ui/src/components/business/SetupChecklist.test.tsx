import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SetupChecklist } from "./SetupChecklist";

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("next/link", () => ({
    default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock("@/client/sdk.gen", () => ({ getChecklistApiV1OnboardingChecklistGet: mocks.get }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ loading: false, user: { id: "u1" } }) }));

const item = (key: string, title: string, done: boolean, required = true, href = "/setup") => ({
    key,
    title,
    hint: `hint for ${key}`,
    href,
    done,
    required,
});

const fresh = {
    items: [
        item("agent", "Set up your phone agent", false),
        item("number", "Connect your phone number", false),
        item("wallet", "Keep money in your wallet", true, true, "/billing"),
        item("test", "Try your agent in the browser", false, true, "/overview"),
        item("first_call", "Take your first real call", false, true, "/usage"),
        item("hours", "Tell callers when you are open", false, false, "/agent-settings"),
    ],
    done: 1,
    total: 6,
    required_done: 1,
    required_total: 5,
    ready: false,
    complete: false,
};

beforeEach(() => vi.clearAllMocks());

describe("SetupChecklist", () => {
    it("shows progress and links each open step to where it is done", async () => {
        mocks.get.mockResolvedValue({ data: fresh });
        render(<SetupChecklist />);

        await screen.findByText("Get ready for your first caller");
        expect(screen.getByText("1 of 5 steps done")).toBeTruthy();
        expect(screen.getByRole("progressbar").getAttribute("aria-valuenow")).toBe("20");
        expect(screen.getByText("Connect your phone number").closest("a")?.getAttribute("href")).toBe("/setup");
        expect(screen.getByText("hint for number")).toBeTruthy();
        // a finished step has no link and no hint
        expect(screen.getByText("Keep money in your wallet").closest("a")).toBeNull();
        expect(screen.queryByText("hint for wallet")).toBeNull();
    });

    it("keeps the extras folded until asked", async () => {
        mocks.get.mockResolvedValue({ data: fresh });
        render(<SetupChecklist />);
        await screen.findByText("Get ready for your first caller");

        expect(screen.queryByText("Tell callers when you are open")).toBeNull();
        fireEvent.click(screen.getByText("Show 1 optional extras"));
        expect(screen.getByText("Tell callers when you are open").closest("a")?.getAttribute("href")).toBe("/agent-settings");
    });

    it("opens the tester from the browser-test step", async () => {
        mocks.get.mockResolvedValue({ data: fresh });
        const onTest = vi.fn();
        render(<SetupChecklist onTestAgent={onTest} />);

        fireEvent.click(await screen.findByText("Try your agent in the browser"));
        expect(onTest).toHaveBeenCalledOnce();
    });

    it("switches to the extras once every required step is done", async () => {
        mocks.get.mockResolvedValue({
            data: {
                ...fresh,
                items: fresh.items.map((i) => ({ ...i, done: i.required })),
                required_done: 5,
                ready: true,
            },
        });
        render(<SetupChecklist />);

        await screen.findByText("Make your agent even better");
        expect(screen.queryByText("Set up your phone agent")).toBeNull();
        expect(screen.queryByRole("progressbar")).toBeNull();
        expect(screen.getByText("Tell callers when you are open")).toBeTruthy();
    });

    it("disappears when everything is done, and when it cannot load", async () => {
        mocks.get.mockResolvedValue({ data: { ...fresh, items: fresh.items.map((i) => ({ ...i, done: true })), ready: true, complete: true } });
        const { container, unmount } = render(<SetupChecklist />);
        await vi.waitFor(() => expect(mocks.get).toHaveBeenCalled());
        expect(container.textContent).toBe("");
        unmount();

        mocks.get.mockResolvedValue({ error: { detail: "boom" } });
        const second = render(<SetupChecklist />);
        await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
        expect(second.container.textContent).toBe("");
    });
});
