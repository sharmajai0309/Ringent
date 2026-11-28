import { describe, expect, it } from "vitest";

import { firstStepPath, isNavItemVisible, parseAccountType, signupHref } from "./account-type";

describe("account type helpers", () => {
    it("accepts only the three known types", () => {
        expect(parseAccountType("business")).toBe("business");
        expect(parseAccountType("enterprise")).toBe("enterprise");
        expect(parseAccountType("reseller")).toBeNull();
        expect(parseAccountType(undefined)).toBeNull();
    });

    it("adds the type to the local sign-up link only", () => {
        expect(signupHref("/auth/signup", "developer")).toBe("/auth/signup?type=developer");
        expect(signupHref("/auth/login", "developer")).toBe("/auth/login");
        expect(signupHref("/handler/sign-up", "business")).toBe("/handler/sign-up");
    });

    it("starts a business on quick setup and everyone else in the builder", () => {
        expect(firstStepPath("business")).toBe("/setup");
        expect(firstStepPath("developer")).toBe("/workflow/create");
        expect(firstStepPath("enterprise")).toBe("/workflow/create");
        expect(firstStepPath(null)).toBe("/workflow/create");
    });

    it("hides builder-only menu entries for a business, nothing for the others", () => {
        expect(isNavItemVisible("business", "/api-keys")).toBe(false);
        expect(isNavItemVisible("business", "/workflow")).toBe(true);
        // Every account type gets the knowledge base.
        expect(isNavItemVisible("business", "/files")).toBe(true);
        expect(isNavItemVisible("developer", "/api-keys")).toBe(true);
        expect(isNavItemVisible(null, "/api-keys")).toBe(true);
    });
});
