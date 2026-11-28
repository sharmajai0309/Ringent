import { describe, expect, it } from "vitest";

import { describeBusiness } from "./describeBusiness";

describe("describeBusiness", () => {
    it("adds hours and filled FAQs as headed sections", () => {
        expect(
            describeBusiness("We sell phones", " 10 to 8 ", [
                { question: "EMI?", answer: "Yes" },
                { question: "half filled", answer: " " },
            ]),
        ).toBe("We sell phones\n\n## Opening hours\n10 to 8\n\n## Frequently asked questions\nQ: EMI?\nA: Yes");
    });

    it("leaves the description alone when nothing extra is given", () => {
        expect(describeBusiness("We sell phones", "", [{ question: "", answer: "" }])).toBe("We sell phones");
    });
});
