import { render, screen } from "@testing-library/react";
import { Inbox } from "lucide-react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "./empty-state";

describe("EmptyState", () => {
  it("shows title, description and action; the action and description are optional", () => {
    const { rerender } = render(
      <EmptyState icon={Inbox} title="No runs yet" description="Place a call to see it here." action={<button>Call</button>} />,
    );
    expect(screen.getByText("No runs yet")).toBeTruthy();
    expect(screen.getByText("Place a call to see it here.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Call" })).toBeTruthy();
    rerender(<EmptyState icon={Inbox} title="Nothing" />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
