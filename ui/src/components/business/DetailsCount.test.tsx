import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DetailsCount, MAX_DETAILS } from "./DetailsCount";

describe("DetailsCount", () => {
    it("shows the length against the limit", () => {
        render(<DetailsCount length={7264} />);
        expect(screen.getByText("7,264 / 12,000 characters")).toBeTruthy();
    });

    it("says by how much a too-long text must shrink instead of cutting it", () => {
        render(<DetailsCount length={MAX_DETAILS + 150} />);
        expect(screen.getByText(/150 characters too long/)).toBeTruthy();
    });
});
