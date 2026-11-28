import { describe, expect, it } from "vitest";

import { messageFromError, meterPercent, minutes, rupees } from "./platform";

describe("platform helpers", () => {
    it("shows no known amount as a dash, never zero", () => {
        expect(rupees(null)).toBe("—");
        expect(rupees(undefined)).toBe("—");
        expect(rupees(150000)).toContain("1,500");
        expect(rupees(0)).toContain("0");
    });
    it("measures a limit, and returns null when the plan has none", () => {
        expect(meterPercent(1, 4)).toBe(25);
        expect(meterPercent(9, 4)).toBe(100);
        expect(meterPercent(0, 0)).toBe(100);
        expect(meterPercent(3, undefined)).toBeNull();
    });
    it("reads the server's message from a plain or a coded error", () => {
        expect(messageFromError({ detail: "Not found" })).toBe("Not found");
        expect(messageFromError({ detail: { code: "plan_limit_agents", message: "Your plan allows 1 agent(s)." } })).toBe("Your plan allows 1 agent(s).");
        expect(messageFromError(undefined)).toBeNull();
    });
    it("formats minutes", () => {
        expect(minutes(90)).toBe("1.5 min");
    });
});
