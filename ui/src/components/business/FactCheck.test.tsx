import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ConfirmedFacts, FactConflicts, useFactCheck } from "./KnowledgeBaseImport";

const mocks = vi.hoisted(() => ({ check: vi.fn(), proceed: vi.fn() }));
vi.mock("@/client/sdk.gen", () => ({
    checkFactConflictsApiV1KnowledgeBaseCheckConflictsPost: mocks.check,
    listDocumentsApiV1KnowledgeBaseDocumentsGet: vi.fn(),
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost: vi.fn(),
}));

function Harness({ details }: { details: string }) {
    const f = useFactCheck();
    return (
        <>
            <button onClick={() => void f.checkThen({ details }, mocks.proceed)}>Save</button>
            <FactConflicts conflicts={f.conflicts} onAnswer={f.answer} />
        </>
    );
}

const conflict = { topic: "Monthly rate", first: "Details: ₹2,000", second: "Details: ₹2,500" };
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save" }));

beforeEach(() => {
    vi.clearAllMocks();
    mocks.check.mockResolvedValue({ data: { checked: true, conflicts: [] } });
});

describe("ConfirmedFacts", () => {
    it("an old answer can be removed", () => {
        const onChange = vi.fn();
        render(<ConfirmedFacts facts={["Opening time: 10 am", "Rate: 2000"]} onChange={onChange} />);
        fireEvent.click(screen.getByRole("button", { name: "Remove Rate: 2000" }));
        expect(onChange).toHaveBeenCalledWith(["Opening time: 10 am"]);
    });
});

describe("useFactCheck", () => {
    it("clean text saves, and the same text is not checked again", async () => {
        render(<Harness details="Monthly 2000" />);
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalledTimes(1));
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalledTimes(2));
        expect(mocks.check).toHaveBeenCalledTimes(1);
    });

    it("a conflict stops the save until the owner says which value is true", async () => {
        mocks.check.mockResolvedValue({ data: { checked: true, conflicts: [conflict] } });
        render(<Harness details="Monthly 2000, monthly 2500" />);
        save();
        const box = await screen.findByRole("alert");
        expect(box.textContent).toContain("Details: ₹2,500");
        expect(mocks.proceed).not.toHaveBeenCalled();
        const use = screen.getByRole("button", { name: "Use my answers" }) as HTMLButtonElement;
        expect(use.disabled).toBe(true);

        fireEvent.click(screen.getByRole("radio", { name: "Details: ₹2,000" }));
        fireEvent.click(use);
        expect(mocks.proceed).toHaveBeenCalledWith(["Monthly rate: ₹2,000"]);
        expect(screen.queryByRole("alert")).toBeNull();

        // The owner already answered for this text.
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalledTimes(2));
        expect(mocks.check).toHaveBeenCalledTimes(1);
    });

    it("both right needs to say when each one applies, and that goes to the agent", async () => {
        mocks.check.mockResolvedValue({ data: { checked: true, conflicts: [conflict] } });
        render(<Harness details="two prices" />);
        save();
        fireEvent.click(await screen.findByRole("radio", { name: "Both are right" }));
        const use = screen.getByRole("button", { name: "Use my answers" }) as HTMLButtonElement;
        expect(use.disabled).toBe(true);
        fireEvent.change(screen.getByLabelText(/When does each one apply/), { target: { value: "2,000 for students" } });
        fireEvent.click(use);
        expect(mocks.proceed).toHaveBeenCalledWith(["Monthly rate: both are right. ₹2,000 and ₹2,500. 2,000 for students"]);
    });

    it("an answer against the hours form must change the form instead", async () => {
        mocks.check.mockResolvedValue({
            data: { checked: true, conflicts: [{ topic: "Opening time", first: "Opening hours form: 10 am", second: "Business details: 11 am" }] },
        });
        render(<Harness details="opens 11" />);
        save();
        fireEvent.click(await screen.findByRole("radio", { name: "Business details: 11 am" }));
        expect(screen.getByText(/Change the form to this time/)).toBeTruthy();
        expect((screen.getByRole("button", { name: "Use my answers" }) as HTMLButtonElement).disabled).toBe(true);

        fireEvent.click(screen.getByRole("radio", { name: "Opening hours form: 10 am" }));
        fireEvent.click(screen.getByRole("button", { name: "Use my answers" }));
        expect(mocks.proceed).toHaveBeenCalledWith(["Opening time: 10 am"]);
    });

    it("changed text is checked again", async () => {
        const { rerender } = render(<Harness details="a" />);
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalledTimes(1));
        rerender(<Harness details="b" />);
        save();
        await waitFor(() => expect(mocks.check).toHaveBeenCalledTimes(2));
    });

    it.each([
        ["an error reply", () => mocks.check.mockResolvedValue({ error: { detail: "Too many" } })],
        ["a network failure", () => mocks.check.mockRejectedValue(new Error("down"))],
        ["a check that could not run", () => mocks.check.mockResolvedValue({ data: { checked: false, conflicts: [] } })],
    ])("%s never stops the save", async (_name, arrange) => {
        arrange();
        render(<Harness details="x" />);
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalled());
    });

    it("nothing written means no model request", async () => {
        render(<Harness details="  " />);
        save();
        await waitFor(() => expect(mocks.proceed).toHaveBeenCalled());
        expect(mocks.check).not.toHaveBeenCalled();
    });
});
