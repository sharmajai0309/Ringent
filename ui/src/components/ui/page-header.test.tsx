import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageHeader } from "./page-header";

describe("PageHeader", () => {
  it("renders one h1, the description and the actions", () => {
    render(<PageHeader title="Billing" description="Credits and usage." actions={<button>Refresh</button>} />);
    expect(screen.getByRole("heading", { level: 1, name: "Billing" })).toBeTruthy();
    expect(screen.getByText("Credits and usage.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Refresh" })).toBeTruthy();
  });
});
