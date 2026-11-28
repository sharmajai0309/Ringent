import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const list = vi.fn();
const restore = vi.fn();
let canManage = true;

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("@/client/sdk.gen", () => ({
  listDeletedDocumentsApiV1KnowledgeBaseDeletedGet: () => list(),
  restoreDocumentApiV1KnowledgeBaseDocumentsDocumentUuidRestorePost: (o: unknown) => restore(o),
}));
vi.mock("@/context/PermissionsContext", () => ({
  usePermissions: () => ({ can: () => canManage }),
}));
vi.mock("@/hooks/useOrganizationTimezone", () => ({ useOrganizationTimezone: () => "Asia/Kolkata" }));

import DeletedDocuments from "./DeletedDocuments";

const doc = {
  document_uuid: "d-1",
  filename: "policy.txt",
  archived_at: "2026-10-01T10:00:00Z",
  purge_at: "2026-10-31T10:00:00Z",
  purge_error: null,
};

describe("deleted documents", () => {
  beforeEach(() => {
    canManage = true;
    list.mockReset();
    restore.mockReset();
  });

  it("shows nothing and asks nothing of someone who cannot manage documents", () => {
    canManage = false;
    const { container } = render(<DeletedDocuments refreshKey={0} onRestored={vi.fn()} />);
    expect(container.textContent).toBe("");
    expect(list).not.toHaveBeenCalled();
  });

  it("lists a deleted document, says when it goes, and restores it", async () => {
    list.mockResolvedValue({ data: [doc] });
    restore.mockResolvedValue({ data: {} });
    const onRestored = vi.fn();
    render(<DeletedDocuments refreshKey={0} onRestored={onRestored} />);
    expect(await screen.findByText("policy.txt")).toBeTruthy();
    expect(screen.getByText(/Removed on/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /restore/i }));
    await waitFor(() => expect(onRestored).toHaveBeenCalled());
    expect(restore).toHaveBeenCalledWith({ path: { document_uuid: "d-1" } });
  });

  it("says plainly when cleanup could not remove the file", async () => {
    list.mockResolvedValue({ data: [{ ...doc, purge_error: "TimeoutError" }] });
    render(<DeletedDocuments refreshKey={0} onRestored={vi.fn()} />);
    expect((await screen.findByRole("alert")).textContent).toContain("could not remove");
  });
});
