import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/crm", async (importOriginal) => ({
    ...(await importOriginal<typeof import("@/lib/crm")>()),
    useCrmMeta: () => ({
        meta: {
            appointment_kinds: ["trial", "session"],
            members: [],
            templates: [{ key: "gym", name: "Gym", installed_version: 1, agent_operations: ["find_customer", "book_appointment"], appointment_kinds: ["trial"] }],
        },
    }),
}));

import { createCrmDefinition, CrmFields, crmFieldsFromDefinition, DEFAULT_CRM_FIELDS, validateCrmFields } from "./CrmToolConfig";

describe("CRM tool settings", () => {
    it("round-trips through the saved definition", () => {
        const value = { ...DEFAULT_CRM_FIELDS, operations: ["find_customer" as const], followUpUserId: "7" };
        const definition = createCrmDefinition(value);
        expect(definition).toMatchObject({ type: "crm", config: { operations: ["find_customer"], follow_up_user_id: 7, appointment_minutes: 60 } });
        expect(crmFieldsFromDefinition(definition)).toEqual(value);
    });

    it("refuses a tool that can do nothing or books nonsense lengths", () => {
        expect(validateCrmFields({ ...DEFAULT_CRM_FIELDS, operations: [] })).toMatch(/at least one/);
        expect(validateCrmFields({ ...DEFAULT_CRM_FIELDS, appointmentMinutes: "5" })).toMatch(/15 to 480/);
        expect(validateCrmFields(DEFAULT_CRM_FIELDS)).toBeNull();
    });

    it("offers the installed template's operations, each still a choice", () => {
        const onChange = vi.fn();
        render(<CrmFields value={{ ...DEFAULT_CRM_FIELDS, operations: [] }} onChange={onChange} />);
        fireEvent.click(screen.getByRole("button", { name: "Use these" }));
        expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ operations: ["find_customer", "book_appointment"], appointmentKind: "trial" }));
        fireEvent.click(screen.getByRole("checkbox", { name: /Save a new enquiry/ }));
        expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ operations: ["create_lead"] }));
    });
});
