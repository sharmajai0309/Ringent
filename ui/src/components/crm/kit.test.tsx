import { fireEvent, render, screen } from "@testing-library/react";
import { Users } from "lucide-react";
import { describe, expect, it, vi } from "vitest";

import { BarList, DataTable, day,State } from "./kit";

type Row = { id: number; name: string };
const columns = [{ key: "n", header: "Name", cell: (r: Row) => r.name }];
const empty = { icon: Users, title: "Nobody yet", description: "Add someone." };

describe("data table", () => {
    it("shows placeholders while loading and the rows after", () => {
        const { container, rerender } = render(<DataTable columns={columns} rows={null} loading rowKey={(r) => r.id} empty={empty} />);
        expect(container.querySelector("[aria-busy]")).toBeTruthy();
        expect(screen.queryByText("Nobody yet")).toBeNull();
        rerender(<DataTable columns={columns} rows={[{ id: 1, name: "Asha" }]} rowKey={(r) => r.id} empty={empty} />);
        expect(screen.getByText("Asha")).toBeTruthy();
    });

    it("explains an empty list", () => {
        render(<DataTable columns={columns} rows={[]} rowKey={(r) => r.id} empty={empty} />);
        expect(screen.getByText("Nobody yet")).toBeTruthy();
        expect(screen.getByText("Add someone.")).toBeTruthy();
    });

    it("shows the error with a way to retry", () => {
        const retry = vi.fn();
        render(<DataTable columns={columns} rows={null} error="Could not load members" onRetry={retry} rowKey={(r) => r.id} empty={empty} />);
        expect(screen.getByRole("alert").textContent).toContain("Could not load members");
        fireEvent.click(screen.getByRole("button", { name: "Try again" }));
        expect(retry).toHaveBeenCalled();
    });
});

describe("status chip", () => {
    it("says the status in words, not just colour", () => {
        render(<><State value="expiring_soon" /><State value="requested" /><State value="under_offer" /><State value={null} /></>);
        expect(screen.getByText("Expiring soon")).toBeTruthy();
        expect(screen.getByText("Waiting for approval")).toBeTruthy();
        expect(screen.getByText("Under offer")).toBeTruthy();
        expect(screen.getByText("—")).toBeTruthy();
    });

    it("falls back to a readable word for an unknown status", () => {
        render(<State value="some_new_state" />);
        expect(screen.getByText("some new state")).toBeTruthy();
    });
});

describe("bar list", () => {
    it("scales bars to the largest value and lists each", () => {
        render(<BarList title="Visits" rows={[{ label: "Mon", value: 10 }, { label: "Tue", value: 5 }]} />);
        expect(screen.getByRole("list").children).toHaveLength(2);
        const bars = document.querySelectorAll<HTMLElement>("li span[style]");
        expect(bars[0].style.width).toBe("100%");
        expect(bars[1].style.width).toBe("50%");
    });

    it("says so when there is nothing to show", () => {
        render(<BarList title="Visits" rows={[]} empty="No check-ins." />);
        expect(screen.getByText("No check-ins.")).toBeTruthy();
    });
});

describe("day", () => {
    it("does not shift a calendar date by the browser time zone", () => {
        expect(day("2026-03-01")).toContain("1");
        expect(day(null)).toBe("—");
    });
});
