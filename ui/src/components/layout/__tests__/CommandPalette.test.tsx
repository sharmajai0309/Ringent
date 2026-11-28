import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push }), usePathname: () => "/overview" }));
vi.mock("@/context/PermissionsContext", () => ({
  usePermissions: () => ({ can: () => true, accountType: "developer", isSuperuser: false }),
}));

import { CommandPalette } from "../CommandPalette";

beforeEach(() => push.mockClear());

const openPalette = () => act(() => void fireEvent.keyDown(window, { key: "k", ctrlKey: true }));

describe("CommandPalette", () => {
  it("opens with Ctrl+K, filters, and opens the chosen page with Enter", () => {
    render(<CommandPalette />);
    expect(screen.queryByRole("combobox")).toBeNull();
    openPalette();
    const input = screen.getByRole("combobox", { name: /search pages/i });
    fireEvent.change(input, { target: { value: "bill" } });
    expect(screen.getAllByRole("option")).toHaveLength(1);
    fireEvent.keyDown(input, { key: "Enter" });
    expect(push).toHaveBeenCalledWith("/billing");
  });

  it("moves with the arrow keys and says when nothing matches", () => {
    render(<CommandPalette />);
    openPalette();
    const input = screen.getByRole("combobox");
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(screen.getAllByRole("option")[1].getAttribute("aria-selected")).toBe("true");
    fireEvent.change(input, { target: { value: "zzzz" } });
    expect(screen.getByText(/nothing matches/i)).toBeTruthy();
  });
});
