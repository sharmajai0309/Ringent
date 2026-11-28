import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import DocumentList from './DocumentList';

const mocks = vi.hoisted(() => ({
  list: vi.fn(),
  approve: vi.fn(),
  can: vi.fn(() => true),
}));
vi.mock('@/client/sdk.gen', () => ({
  listDocumentsApiV1KnowledgeBaseDocumentsGet: mocks.list,
  approveDocumentApiV1KnowledgeBaseDocumentsDocumentUuidApprovePost: mocks.approve,
  deleteDocumentApiV1KnowledgeBaseDocumentsDocumentUuidDelete: vi.fn(),
  reprocessDocumentApiV1KnowledgeBaseDocumentsDocumentUuidReprocessPost: vi.fn(),
}));
vi.mock('@/context/PermissionsContext', () => ({ usePermissions: () => ({ can: mocks.can }) }));
vi.mock('@/hooks/useOrganizationTimezone', () => ({ useOrganizationTimezone: () => 'Asia/Kolkata' }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn() } }));

const base = {
  id: 1, file_hash: 'h', mime_type: 'text/markdown', processing_status: 'completed', total_chunks: 2,
  retrieval_mode: 'chunked', custom_metadata: {}, docling_metadata: {}, created_at: '2026-11-04T00:00:00Z',
  updated_at: '2026-11-04T00:00:00Z', organization_id: 1, created_by: 1, is_active: true, has_live_content: true,
  file_size_bytes: 10, security_flags: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  mocks.can.mockReturnValue(true);
  mocks.list.mockResolvedValue({
    data: { documents: [
      { ...base, document_uuid: 'u1', filename: 'prices.md', security_status: 'clean' },
      { ...base, id: 2, document_uuid: 'u2', filename: 'offers.md', security_status: 'quarantined' },
    ], total: 2 },
  });
});

describe('documents held for review', () => {
  it('shows which document is held and lets the owner approve only that one', async () => {
    mocks.approve.mockResolvedValue({ data: {} });
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<DocumentList refreshTrigger={0} />);
    expect(await screen.findByText('Held for review')).toBeTruthy();
    expect(screen.getAllByText(/Held for review/).length).toBeGreaterThan(0);
    expect(screen.queryByLabelText('Approve prices.md')).toBeNull();
    fireEvent.click(screen.getByLabelText('Approve offers.md'));
    await waitFor(() => expect(mocks.approve).toHaveBeenCalledWith({ path: { document_uuid: 'u2' } }));
  });

  it('does not offer approval to a member who cannot manage documents', async () => {
    mocks.can.mockReturnValue(false);
    render(<DocumentList refreshTrigger={0} />);
    await screen.findByText('Held for review');
    expect(screen.queryByLabelText('Approve offers.md')).toBeNull();
  });
});
