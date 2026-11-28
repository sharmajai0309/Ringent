import { describe, expect, it } from "vitest";

import type { MetaOut } from "@/client/types.gen";

import { appointmentTone, crmLabel, formatMoney, hasModule, humanize, lifecycleTone, memberLabel, syncTone } from "./crm";

const meta = {
    labels: { contacts: "Members", staff: "Trainer" },
    modules: ["contacts", "gym_memberships"],
    members: [{ id: 3, email: "desk@gym.in", role: "front_desk" }],
} as unknown as MetaOut;

describe("crm helpers", () => {
    it("uses the business's own words, then plain defaults", () => {
        expect(crmLabel(meta, "contacts")).toBe("Members");
        expect(crmLabel(meta, "leads")).toBe("Leads");
        expect(crmLabel(null, "staff")).toBe("Staff member");
    });

    it("knows which modules are installed", () => {
        expect(hasModule(meta, "gym_memberships")).toBe(true);
        expect(hasModule(null, "gym_memberships")).toBe(false);
    });

    it("never relies on colour alone: every status has a tone and a word", () => {
        expect(lifecycleTone("customer")).toBe("success");
        expect(appointmentTone("no_show")).toBe("warning");
        expect(syncTone("conflict")).toBe("warning");
        expect(syncTone("failed")).toBe("danger");
        expect(humanize("site_visit")).toBe("Site visit");
    });

    it("names people and money plainly", () => {
        expect(memberLabel(meta, 3)).toBe("desk@gym.in");
        expect(memberLabel(meta, null)).toBe("Unassigned");
        expect(formatMoney(null)).toBe("—");
        expect(formatMoney("1500.00")).toContain("1,500");
    });
});
