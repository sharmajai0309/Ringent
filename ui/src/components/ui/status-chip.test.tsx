import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusChip } from "./status-chip";

describe("StatusChip", () => {
  it("shows the label with a tone, and the dot is hidden from assistive tech", () => {
    const { container } = render(<StatusChip tone="danger">Failed</StatusChip>);
    const chip = screen.getByText("Failed");
    expect(chip.className).toContain("text-red-800");
    expect(container.querySelector("[aria-hidden]")).toBeTruthy();
  });

  it("pulses only when asked, and not for reduced motion", () => {
    const { container, rerender } = render(<StatusChip tone="info">Running</StatusChip>);
    expect(container.querySelector(".animate-pulse")).toBeNull();
    rerender(<StatusChip tone="info" pulse>Running</StatusChip>);
    expect(container.querySelector(".motion-reduce\\:animate-none")).toBeTruthy();
  });
});
