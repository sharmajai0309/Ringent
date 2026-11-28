import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PlanDemo } from "../PlanDemo";

describe("PlanDemo", () => {
  it("highlights the words a topic was built from when it is selected", () => {
    const { container } = render(<PlanDemo />);
    const highlighted = () => [...container.querySelectorAll("span.bg-rs-accent\\/20")].map((n) => n.textContent ?? "");

    expect(highlighted().join(" ")).toContain("EMI is available");

    fireEvent.click(screen.getByRole("button", { name: /Exchange/ }));
    expect(highlighted().join(" ")).toContain("exchange an old phone");
    expect(highlighted().join(" ")).not.toContain("EMI is available");
    expect(screen.getByRole("button", { name: /Exchange/ }).getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByRole("button", { name: /Offers and payments/ }).getAttribute("aria-pressed")).toBe("false");
  });
});
