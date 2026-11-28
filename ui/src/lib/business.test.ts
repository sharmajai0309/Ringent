import { beforeEach, describe, expect, it, vi } from "vitest";

import { businessHome, getActiveBusinessId, setActiveBusinessId, storedBusinessId, templateName } from "./business";

describe("the selected business", () => {
    beforeEach(() => {
        window.localStorage.clear();
        setActiveBusinessId(null);
    });

    it("is remembered between visits and read back as a number", () => {
        setActiveBusinessId(7);
        expect(getActiveBusinessId()).toBe(7);
        expect(storedBusinessId()).toBe(7);
        setActiveBusinessId(null);
        expect(storedBusinessId()).toBeNull();
    });

    it("ignores a stored value that is not a business id", () => {
        window.localStorage.setItem("ringent.business", "abc");
        expect(storedBusinessId()).toBeNull();
        window.localStorage.setItem("ringent.business", "-3");
        expect(storedBusinessId()).toBeNull();
    });

    it("still works when storage is blocked", () => {
        const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
            throw new Error("blocked");
        });
        setActiveBusinessId(4);
        expect(getActiveBusinessId()).toBe(4);
        spy.mockRestore();
    });

    it("opens each business at its own home", () => {
        expect(businessHome("gym")).toBe("/crm/gym");
        expect(businessHome("real_estate")).toBe("/crm/estate");
        expect(businessHome(null)).toBe("/crm");
        expect(templateName("real_estate")).toBe("Real estate");
        expect(templateName(null)).toBe("General");
    });
});
