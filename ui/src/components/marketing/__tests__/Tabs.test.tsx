import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Tabs } from "../Tabs";

const TABS = [
  { id: "a", label: "Alpha", content: <p>alpha panel</p> },
  { id: "b", label: "Beta", content: <p>beta panel</p> },
  { id: "c", label: "Gamma", content: <p>gamma panel</p> },
];

describe("Tabs", () => {
  it("shows only the selected panel and switches on click", () => {
    render(<Tabs tabs={TABS} label="Letters" />);
    expect(screen.getByRole("tab", { name: "Alpha" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("alpha panel").closest("[role=tabpanel]")?.hasAttribute("hidden")).toBe(false);
    expect(screen.getByText("beta panel", { selector: "p" }).closest("[role=tabpanel]")?.hasAttribute("hidden")).toBe(true);

    fireEvent.click(screen.getByRole("tab", { name: "Beta" }));
    expect(screen.getByRole("tab", { name: "Beta" }).getAttribute("aria-selected")).toBe("true");
    expect(screen.getByText("beta panel").closest("[role=tabpanel]")?.hasAttribute("hidden")).toBe(false);
    expect(screen.getByText("alpha panel").closest("[role=tabpanel]")?.hasAttribute("hidden")).toBe(true);
  });

  it("moves between tabs with the arrow keys and wraps around", () => {
    render(<Tabs tabs={TABS} label="Letters" />);
    const alpha = screen.getByRole("tab", { name: "Alpha" });
    fireEvent.keyDown(alpha, { key: "ArrowLeft" });
    expect(screen.getByRole("tab", { name: "Gamma" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(screen.getByRole("tab", { name: "Gamma" }), { key: "ArrowRight" });
    expect(screen.getByRole("tab", { name: "Alpha" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.keyDown(alpha, { key: "End" });
    expect(screen.getByRole("tab", { name: "Gamma" }).getAttribute("aria-selected")).toBe("true");
  });

  it("keeps a single tab stop: only the selected tab is focusable", () => {
    render(<Tabs tabs={TABS} label="Letters" />);
    const tabIndexes = screen.getAllByRole("tab").map((tab) => tab.getAttribute("tabindex"));
    expect(tabIndexes).toEqual(["0", "-1", "-1"]);
  });

  it("builds ids from the label so server and browser markup match", () => {
    // useId() values differed between the server render and hydration and made
    // React report a mismatch on every id; label-derived ids are identical in
    // any render of the same page.
    const first = render(<Tabs tabs={TABS} label="Code examples" />);
    const ids = screen.getAllByRole("tab").map((tab) => `${tab.id}|${tab.getAttribute("aria-controls")}`);
    first.unmount();
    render(<Tabs tabs={TABS} label="Code examples" />);
    expect(screen.getAllByRole("tab").map((tab) => `${tab.id}|${tab.getAttribute("aria-controls")}`)).toEqual(ids);
    expect(ids[0]).toBe("tabs-code-examples-tab-a|tabs-code-examples-panel-a");
  });
});
