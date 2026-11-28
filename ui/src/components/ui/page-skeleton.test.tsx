import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageSkeleton } from "./page-skeleton";

describe("PageSkeleton", () => {
  it("announces loading and renders each variant's shape", () => {
    const { container, rerender } = render(<PageSkeleton variant="cards" />);
    expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("true");
    expect(container.querySelectorAll(".md\\:grid-cols-2 > *")).toHaveLength(4);
    rerender(<PageSkeleton variant="list" />);
    expect(container.querySelectorAll(".space-y-3 > *")).toHaveLength(5);
    rerender(<PageSkeleton variant="table" />);
    expect(container.querySelectorAll("[data-slot=skeleton]").length).toBeGreaterThan(6);
  });
});
