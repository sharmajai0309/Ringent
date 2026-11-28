import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const capture = vi.fn();
vi.mock("@sentry/nextjs", () => ({ captureException: (e: unknown) => capture(e) }));

import { RouteError } from "./route-error";

describe("RouteError", () => {
  it("reports the error, hides its text, shows the reference and retries", () => {
    const reset = vi.fn();
    const error = Object.assign(new Error("secret db password"), { digest: "abc123" });
    render(<RouteError error={error} reset={reset} />);
    expect(capture).toHaveBeenCalledWith(error);
    expect(screen.queryByText(/secret db password/)).toBeNull();
    expect(screen.getByText(/abc123/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(reset).toHaveBeenCalled();
  });
});
