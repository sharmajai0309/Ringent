import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { StickySaveBar } from "./sticky-save-bar";

const props = { saving: false, canSave: true, onSave: vi.fn(), onDiscard: vi.fn() };

describe("StickySaveBar", () => {
  it("renders nothing while the form is clean", () => {
    const { container } = render(<StickySaveBar {...props} dirty={false} />);
    expect(container.firstChild).toBeNull();
  });

  it("announces unsaved changes and saves or discards", () => {
    render(<StickySaveBar {...props} dirty />);
    expect(screen.getByRole("status").textContent).toContain("Unsaved changes");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    expect(props.onSave).toHaveBeenCalled();
    expect(props.onDiscard).toHaveBeenCalled();
  });

  it("disables Save when the form is invalid and both buttons while saving", () => {
    const { rerender } = render(<StickySaveBar {...props} dirty canSave={false} />);
    expect((screen.getByRole("button", { name: "Save changes" }) as HTMLButtonElement).disabled).toBe(true);
    rerender(<StickySaveBar {...props} dirty saving />);
    expect((screen.getByRole("button", { name: "Discard" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
