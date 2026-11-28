import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import DocumentUpload from "./DocumentUpload";

const mocks = vi.hoisted(() => ({ caps: vi.fn(), prepare: vi.fn(), uploadUrl: vi.fn(), process: vi.fn(), list: vi.fn() }));
vi.mock("@/client/sdk.gen", () => ({
    getCapabilitiesApiV1KnowledgeBaseCapabilitiesGet: mocks.caps,
    prepareKnowledgeTextApiV1KnowledgeBasePrepareTextPost: mocks.prepare,
    getUploadUrlApiV1KnowledgeBaseUploadUrlPost: mocks.uploadUrl,
    processDocumentApiV1KnowledgeBaseProcessDocumentPost: mocks.process,
    listDocumentsApiV1KnowledgeBaseDocumentsGet: mocks.list,
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const choose = (container: HTMLElement) =>
    fireEvent.change(container.querySelector('input[type="file"]')!, {
        target: { files: [new File(["long"], "gym.pdf")] },
    });

beforeEach(() => {
    vi.clearAllMocks();
    mocks.caps.mockResolvedValue({ data: { chunked_search_available: true } });
    mocks.prepare.mockResolvedValue({
        data: { text: "short", original_chars: 15000, limit: 12000, condensed: true, lost_numbers: [], note: "" },
    });
    mocks.uploadUrl.mockResolvedValue({ data: { upload_url: "https://s/put", document_uuid: "d1", s3_key: "k/gym.md" } });
    mocks.process.mockResolvedValue({ data: {} });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true }));
});

describe("DocumentUpload", () => {
    it("a full document is read, edited, then saved as the edited text", async () => {
        const done = vi.fn();
        const { container } = render(<DocumentUpload onUploadSuccess={done} />);
        choose(container);
        fireEvent.click(screen.getByRole("button", { name: "Continue" }));
        const box = await screen.findByLabelText("Knowledge base text");
        expect(mocks.uploadUrl).not.toHaveBeenCalled();
        fireEvent.change(box, { target: { value: "edited" } });
        fireEvent.click(screen.getByRole("button", { name: "Save" }));
        await waitFor(() => expect(done).toHaveBeenCalled());
        expect(mocks.uploadUrl.mock.calls[0][0].body.filename).toBe("gym.md");
        const sent = vi.mocked(fetch).mock.calls[0][1]!.body as File;
        expect(sent.name).toBe("gym.md");
        expect(mocks.process.mock.calls[0][0].body.retrieval_mode).toBe("full_document");
    });

    it("chunked search uploads the file as it is, or says why it is off", async () => {
        const { container, unmount } = render(<DocumentUpload onUploadSuccess={vi.fn()} />);
        choose(container);
        fireEvent.click(await screen.findByRole("radio", { name: /Chunked Search/ }));
        fireEvent.click(screen.getByRole("button", { name: "Upload & Process" }));
        await waitFor(() => expect(mocks.process).toHaveBeenCalled());
        expect(mocks.prepare).not.toHaveBeenCalled();
        unmount();

        mocks.caps.mockResolvedValue({ data: { chunked_search_available: false } });
        const second = render(<DocumentUpload onUploadSuccess={vi.fn()} />);
        choose(second.container);
        expect(await screen.findByText(/not set up or is out of credit/)).toBeTruthy();
        expect((screen.getByRole("radio", { name: /Chunked Search/ }) as HTMLButtonElement).disabled).toBe(true);
    });
});
