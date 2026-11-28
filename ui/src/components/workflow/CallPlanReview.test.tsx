import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { CallPlan } from "@/client/types.gen";

import { CallPlanReview } from "./CallPlanReview";

const plan = (): CallPlan => ({
    business_name: "Mobile Plaza",
    role: "sales assistant",
    topics: [
        { playbook: "pricing", title: "Price and stock", facts: "Never invent a price.", enabled: true },
        { playbook: "payments", title: "EMI", facts: "Tenures as listed.", enabled: true },
    ],
    general_rules: "Be polite.",
});

function setup(overrides: Partial<CallPlan> = {}) {
    const onChange = vi.fn();
    const onCreate = vi.fn();
    render(
        <CallPlanReview
            plan={{ ...plan(), ...overrides }}
            source="ai"
            creating={false}
            error={null}
            onChange={onChange}
            onBack={() => {}}
            onCreate={onCreate}
        />,
    );
    return { onChange, onCreate };
}

describe("CallPlanReview", () => {
    it("lists every topic with how much of the owner's text it holds", () => {
        setup();
        expect(screen.getAllByText("Price and stock").length).toBeGreaterThan(0);
        expect(screen.getAllByText("EMI").length).toBeGreaterThan(0);
        expect(screen.getByText("Topics (2)")).toBeTruthy();
    });

    it("creates the agent from the plan", () => {
        const { onCreate } = setup();
        fireEvent.click(screen.getByRole("button", { name: "Create agent" }));
        expect(onCreate).toHaveBeenCalled();
    });

    it("blocks creation when two topics share a name", () => {
        setup({
            topics: [
                { playbook: "pricing", title: "Same", facts: "", enabled: true },
                { playbook: "offers", title: "same", facts: "", enabled: true },
            ],
        });
        expect(screen.getByText("Two topics have the same name.")).toBeTruthy();
        expect((screen.getByRole("button", { name: "Create agent" }) as HTMLButtonElement).disabled).toBe(true);
    });

    it("blocks creation when every topic is switched off", () => {
        setup({ topics: [{ playbook: "pricing", title: "Price", facts: "", enabled: false }] });
        expect((screen.getByRole("button", { name: "Create agent" }) as HTMLButtonElement).disabled).toBe(true);
    });

    it("moves a topic up", () => {
        const { onChange } = setup();
        fireEvent.click(screen.getAllByRole("button", { name: "Move up" })[1]);
        expect(onChange.mock.calls[0][0].topics[0].title).toBe("EMI");
    });
});
