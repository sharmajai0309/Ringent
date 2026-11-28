import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { KnowledgeBaseImport } from "./KnowledgeBaseImport";

const mocks = vi.hoisted(() => ({ prepare: vi.fn(), list: vi.fn() }));
vi.mock("@/client/sdk.gen", () => ({
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost: mocks.prepare,
    listDocumentsApiV1KnowledgeBaseDocumentsGet: mocks.list,
}));

const prepared = (over = {}) => ({
    text: "short text", original_chars: 15321, limit: 12000, condensed: true, lost_numbers: [], note: "", ...over,
});

const upload = (name = "kb.md") =>
    fireEvent.change(screen.getByLabelText("Knowledge base file"), {
        target: { files: [new File(["x"], name)] },
    });

beforeEach(() => {
    vi.clearAllMocks();
    mocks.prepare.mockResolvedValue({ data: prepared() });
});

describe("KnowledgeBaseImport", () => {
    it("always states the limit and what happens to a longer file", () => {
        render(<KnowledgeBaseImport current="" onChange={vi.fn()} />);
        expect(screen.getByText(/up to 12,000 characters.*we shorten it/)).toBeTruthy();
    });

    it("shows the shortened text to edit, and only Save changes the box", async () => {
        const onChange = vi.fn();
        render(<KnowledgeBaseImport current="" onChange={onChange} />);
        upload();
        const box = await screen.findByLabelText("Knowledge base text");
        expect(screen.getByText(/shortened your file from 15,321/)).toBeTruthy();
        expect(onChange).not.toHaveBeenCalled();
        fireEvent.change(box, { target: { value: "edited by owner" } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(onChange).toHaveBeenCalledWith("edited by owner");
    });

    it("adds to what is already written and asks only for the room left", async () => {
        const onChange = vi.fn();
        render(<KnowledgeBaseImport current="Open 10 to 8" onChange={onChange} />);
        upload();
        await screen.findByLabelText("Knowledge base text");
        expect(mocks.prepare.mock.calls[0][0].body.max_chars).toBe(12000 - 14);
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        expect(onChange).toHaveBeenCalledWith("Open 10 to 8\n\nshort text");
    });

    it("warns about lost numbers and cannot save over the limit", async () => {
        mocks.prepare.mockResolvedValue({
            data: prepared({ text: "x".repeat(12001), condensed: false, lost_numbers: ["18000"], note: "Please shorten it here." }),
        });
        render(<KnowledgeBaseImport current="" onChange={vi.fn()} />);
        upload();
        await screen.findByLabelText("Knowledge base text");
        expect(screen.getByText(/18000/)).toBeTruthy();
        expect(screen.getByText("Please shorten it here.")).toBeTruthy();
        expect((screen.getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled).toBe(true);
    });

    it("Cancel leaves the box alone; a full box cannot take a file; errors show", async () => {
        const onChange = vi.fn();
        const { rerender } = render(<KnowledgeBaseImport current="" onChange={onChange} />);
        upload();
        await screen.findByLabelText("Knowledge base text");
        fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
        expect(onChange).not.toHaveBeenCalled();

        mocks.prepare.mockResolvedValue({ error: { detail: "No readable text was found in the file." } });
        upload();
        await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("No readable text"));

        rerender(<KnowledgeBaseImport current={"y".repeat(11500)} onChange={onChange} />);
        expect((screen.getByRole("button", { name: /Upload a file/ }) as HTMLButtonElement).disabled).toBe(true);
    });
});
