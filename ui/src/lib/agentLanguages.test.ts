import { describe, expect, it } from "vitest";

import { AGENT_LANGUAGES, isNewLanguage, languageLabel } from "./agentLanguages";

describe("agent languages", () => {
    it("offers every language the API accepts, once", () => {
        const values = AGENT_LANGUAGES.map((l) => l.value);
        expect(new Set(values)).toEqual(new Set(["hi", "en", "hinglish", "mr", "ta", "te", "bn", "kn"]));
        expect(values.length).toBe(new Set(values).size);
    });

    it("keeps Hindi and English first and marks only the newer languages", () => {
        expect(AGENT_LANGUAGES.slice(0, 2).map((l) => l.value)).toEqual(["hi", "en"]);
        expect(isNewLanguage("hi")).toBe(false);
        expect(isNewLanguage("en")).toBe(false);
        for (const l of ["hinglish", "mr", "ta", "te", "bn", "kn"] as const) expect(isNewLanguage(l)).toBe(true);
    });

    it("has a readable label for each", () => {
        expect(languageLabel("ta")).toBe("Tamil");
        expect(languageLabel("hinglish")).toContain("Hinglish");
    });
});
