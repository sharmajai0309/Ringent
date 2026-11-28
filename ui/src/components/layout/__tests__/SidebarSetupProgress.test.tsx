import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { SidebarSetupProgress } from "../SidebarSetupProgress";

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("next/link", () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock("@/client/sdk.gen", () => ({ getChecklistApiV1OnboardingChecklistGet: mocks.get }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ loading: false, user: { id: "u1" } }) }));

const item = (key: string, title: string, done: boolean, required = true) => ({
  key,
  title,
  hint: `hint for ${key}`,
  href: "/setup",
  done,
  required,
});

const state = (over: object) => ({
  data: {
    items: [item("agent", "Set up your phone agent", false), item("wallet", "Keep money in your wallet", true)],
    done: 1,
    total: 2,
    required_done: 1,
    required_total: 2,
    ready: false,
    complete: false,
    ...over,
  },
});

beforeEach(() => vi.clearAllMocks());

describe("SidebarSetupProgress", () => {
  it("shows the progress and opens the remaining steps", async () => {
    mocks.get.mockResolvedValue(state({}));
    render(<SidebarSetupProgress />);
    const button = await screen.findByRole("button", { name: "Setup: 1 of 2 steps done" });
    expect(screen.getByText("1/2")).toBeTruthy();
    fireEvent.click(button);
    expect(await screen.findByText("Set up your phone agent")).toBeTruthy();
    expect(screen.getByText("Get ready for your first caller")).toBeTruthy();
  });

  it("renders nothing once setup is complete, and only the ring when collapsed", async () => {
    mocks.get.mockResolvedValue(state({ complete: true }));
    const { container, rerender } = render(<SidebarSetupProgress />);
    await vi.waitFor(() => expect(mocks.get).toHaveBeenCalled());
    expect(container.querySelector("button")).toBeNull();

    mocks.get.mockResolvedValue(state({}));
    rerender(<SidebarSetupProgress collapsed key="c" />);
    await screen.findByRole("button", { name: /Setup: 1 of 2/ });
    expect(screen.queryByText("1/2")).toBeNull();
  });
});
