import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Button } from "./button";

describe("Button motion", () => {
  it("gives press feedback in 150 ms and switches it off for reduced motion", () => {
    render(<Button>Save</Button>);
    const cls = screen.getByRole("button", { name: "Save" }).className;
    expect(cls).toContain("duration-150");
    expect(cls).toContain("active:scale-[0.98]");
    expect(cls).toContain("motion-reduce:active:scale-100");
    expect(cls).toContain("cursor-pointer");
  });
});
