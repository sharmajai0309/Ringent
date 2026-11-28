'use client';

import { FolderOpen, Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { toast } from 'sonner';

import {
  createCollectionApiV1KnowledgeBaseCollectionsPost,
  deleteCollectionApiV1KnowledgeBaseCollectionsCollectionUuidDelete,
  listCollectionsApiV1KnowledgeBaseCollectionsGet,
  listDocumentsApiV1KnowledgeBaseDocumentsGet,
  setCollectionDocumentsApiV1KnowledgeBaseCollectionsCollectionUuidDocumentsPut,
} from '@/client/sdk.gen';
import type { CollectionResponse, DocumentResponseSchema } from '@/client/types.gen';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { useBusiness } from '@/context/BusinessContext';
import { usePermissions } from '@/context/PermissionsContext';
import { detailFromError } from '@/lib/apiError';

/** Named groups of documents. An agent step can use a whole collection; documents added to it
 * later reach that agent on its next call. */
export default function Collections({ refreshKey }: { refreshKey: number }) {
  const { can } = usePermissions();
  const { businesses } = useBusiness();
  const canManage = can('tools.manage', 'knowledge.manage');
  const [collections, setCollections] = useState<CollectionResponse[] | null>(null);
  const [documents, setDocuments] = useState<DocumentResponseSchema[]>([]);
  const [name, setName] = useState('');
  const [editing, setEditing] = useState<CollectionResponse | null>(null);
  const [chosen, setChosen] = useState<Set<string>>(new Set());

  const load = useCallback(async () => {
    const [c, d] = await Promise.all([
      listCollectionsApiV1KnowledgeBaseCollectionsGet(),
      listDocumentsApiV1KnowledgeBaseDocumentsGet({ query: { limit: 100 } }),
    ]);
    setCollections(c.data ?? []);
    setDocuments(d.data?.documents ?? []);
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshKey]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    const r = await createCollectionApiV1KnowledgeBaseCollectionsPost({ body: { name } });
    if (r.error) {
      toast.error(detailFromError(r.error, 'Could not create the collection'));
      return;
    }
    setName('');
    await load();
  };

  const remove = async (c: CollectionResponse) => {
    const r = await deleteCollectionApiV1KnowledgeBaseCollectionsCollectionUuidDelete({ path: { collection_uuid: c.collection_uuid } });
    if (r.error) toast.error(detailFromError(r.error, 'Could not delete'));
    else toast.success(`"${c.name}" deleted. Its documents stay.`);
    await load();
  };

  const saveDocuments = async () => {
    if (!editing) return;
    const r = await setCollectionDocumentsApiV1KnowledgeBaseCollectionsCollectionUuidDocumentsPut({
      path: { collection_uuid: editing.collection_uuid },
      body: { document_uuids: Array.from(chosen) },
    });
    if (r.error) {
      toast.error(detailFromError(r.error, 'Could not save'));
      return;
    }
    toast.success('Collection saved');
    setEditing(null);
    await load();
  };

  const nameOf = (uuid: string) => documents.find((d) => d.document_uuid === uuid)?.filename ?? 'Document';

  return (
    <Card className="mt-6">
      <CardHeader>
        <CardTitle>Collections</CardTitle>
        <CardDescription>Group documents (pricing, policies, timetable) and give an agent a whole group in its step settings.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {collections === null ? (
          <div className="h-16 animate-pulse rounded bg-muted" />
        ) : collections.length === 0 ? (
          <p className="text-sm text-muted-foreground">No collections yet.</p>
        ) : (
          <ul className="divide-y">
            {collections.map((c) => (
              <li key={c.collection_uuid} className="flex flex-col gap-2 py-3 md:flex-row md:items-center md:justify-between">
                <div className="min-w-0">
                  <p className="flex items-center gap-2 font-medium"><FolderOpen className="h-4 w-4 text-muted-foreground" aria-hidden />{c.name}<span className="text-xs font-normal text-muted-foreground">{c.business_id ? businesses.find((b) => b.id === c.business_id)?.name ?? '' : 'Not assigned to a business'}</span></p>
                  <p className="truncate text-sm text-muted-foreground">
                    {c.document_uuids.length ? c.document_uuids.map(nameOf).join(', ') : 'Empty'}
                  </p>
                </div>
                {canManage && (
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" onClick={() => { setEditing(c); setChosen(new Set(c.document_uuids)); }}>Choose documents</Button>
                    <Button size="icon" variant="ghost" aria-label={`Delete ${c.name}`} onClick={() => remove(c)}><Trash2 className="h-4 w-4" /></Button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {canManage && (
          <form onSubmit={create} className="flex gap-2">
            <Input aria-label="New collection name" placeholder="e.g. Pricing and plans" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} required />
            <Button type="submit"><Plus className="mr-1 h-4 w-4" />Create</Button>
          </form>
        )}
      </CardContent>
      <Dialog open={editing !== null} onOpenChange={(o) => !o && setEditing(null)}>
        <DialogContent className="max-h-[80vh] overflow-y-auto sm:max-w-md">
          <DialogHeader>
            <DialogTitle>Documents in {editing?.name}</DialogTitle>
            <DialogDescription>Agents using this collection read these, from their next call.</DialogDescription>
          </DialogHeader>
          {documents.length === 0 ? <p className="text-sm text-muted-foreground">Upload a document first.</p> : (
            <ul className="space-y-1">
              {documents.map((d) => (
                <li key={d.document_uuid}>
                  <label className="flex min-h-11 cursor-pointer items-center gap-3 rounded-md px-2 hover:bg-accent">
                    <input type="checkbox" className="h-4 w-4" checked={chosen.has(d.document_uuid)}
                      onChange={(e) => setChosen((s) => { const n = new Set(s); if (e.target.checked) n.add(d.document_uuid); else n.delete(d.document_uuid); return n; })} />
                    <span className="min-w-0 truncate text-sm">{d.filename}</span>
                    {d.processing_status !== 'completed' && <span className="text-xs text-muted-foreground">{d.processing_status}</span>}
                  </label>
                </li>
              ))}
            </ul>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={() => setEditing(null)}>Cancel</Button>
            <Button onClick={saveDocuments}>Save</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </Card>
  );
}
