import { describe, expect, it } from "vitest";

import { formFromProfile, isValidPhone, isValidWebsite, validateAbout, validateBusiness } from "./onboarding-profile";

const filled = { ...formFromProfile(null), name: "Asha Rao", company_name: "Glow Salon" };

describe("onboarding profile validation", () => {
    it("accepts Indian mobiles in common spellings and international numbers", () => {
        for (const ok of ["98765 43210", "+91 98765-43210", "09876543210", "919876543210", "+44 20 7946 0958"]) {
            expect(isValidPhone(ok), ok).toBe(true);
        }
        for (const bad of ["12345", "5876543210", "abcdefghij", "+12"]) {
            expect(isValidPhone(bad), bad).toBe(false);
        }
    });

    it("accepts a website with or without a scheme but not plain words", () => {
        expect(isValidWebsite("www.example.com")).toBe(true);
        expect(isValidWebsite("https://shop.in/x")).toBe(true);
        expect(isValidWebsite("nodots")).toBe(false);
        expect(isValidWebsite("ftp://example.com")).toBe(false);
    });

    it("step 2 needs a name and a company; the optional fields only have to be valid when filled", () => {
        expect(Object.keys(validateAbout(formFromProfile(null))).sort()).toEqual(["company_name", "name"]);
        expect(validateAbout(filled)).toEqual({});
        expect(validateAbout({ ...filled, phone: "123" }).phone).toBeTruthy();
        expect(validateAbout({ ...filled, website: "nodots" }).website).toBeTruthy();
        expect(validateAbout({ ...filled, phone: "", website: "" })).toEqual({});
    });

    it("step 3 needs a business type and nothing else", () => {
        expect(validateBusiness(filled).business_type).toBeTruthy();
        expect(validateBusiness({ ...filled, business_type: "salon" })).toEqual({});
    });
});
