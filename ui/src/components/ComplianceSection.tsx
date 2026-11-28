"use client";

import { Search, Trash2, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  addDoNotCallApiV1OrganizationsDoNotCallPost,
  deleteDoNotCallApiV1OrganizationsDoNotCallEntryIdDelete,
  getPreferencesApiV1OrganizationsPreferencesGet,
  importDoNotCallApiV1OrganizationsDoNotCallImportPost,
  listDoNotCallApiV1OrganizationsDoNotCallGet,
  savePreferencesApiV1OrganizationsPreferencesPut,
} from "@/client/sdk.gen";
import type { DoNotCallEntry } from "@/client/types.gen";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { usePermissions } from "@/context/PermissionsContext";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";

const PAGE_SIZE = 20;

const SOURCE_LABELS: Record<string, string> = {
  manual: "Added",
  import: "Imported",
  call: "Asked on call",
};

function CallingHours({ canEdit }: { canEdit: boolean }) {
  const [enabled, setEnabled] = useState(true);
  const [start, setStart] = useState("09:00");
  const [end, setEnd] = useState("21:00");
  const [timezone, setTimezone] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    getPreferencesApiV1OrganizationsPreferencesGet().then((res) => {
      if (res.data) {
        setEnabled(res.data.calling_hours_enabled ?? true);
        setStart(res.data.calling_hours_start ?? "09:00");
        setEnd(res.data.calling_hours_end ?? "21:00");
        setTimezone(res.data.timezone ?? null);
      }
      setLoaded(true);
    });
  }, []);

  const save = async () => {
    setSaving(true);
    try {
      const res = await savePreferencesApiV1OrganizationsPreferencesPut({
        body: {
          calling_hours_enabled: enabled,
          calling_hours_start: start,
          calling_hours_end: end,
        },
      });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't save calling hours"));
        return;
      }
      toast.success("Calling hours saved");
    } finally {
      setSaving(false);
    }
  };

  if (!loaded) return null;

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-4">
        <div>
          <Label htmlFor="calling-hours-enabled">Restrict campaign calling hours</Label>
          <p className="text-sm text-muted-foreground">
            Campaigns only dial inside this window ({timezone ?? "Asia/Kolkata"} time). TRAI allows
            telemarketing calls 09:00-21:00.
          </p>
        </div>
        <Switch id="calling-hours-enabled" checked={enabled} onCheckedChange={setEnabled} disabled={!canEdit} />
      </div>
      {enabled && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1">
            <Label htmlFor="calling-hours-start">From</Label>
            <Input id="calling-hours-start" type="time" value={start} onChange={(e) => setStart(e.target.value)} className="w-32" disabled={!canEdit} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="calling-hours-end">To</Label>
            <Input id="calling-hours-end" type="time" value={end} onChange={(e) => setEnd(e.target.value)} className="w-32" disabled={!canEdit} />
          </div>
        </div>
      )}
      {canEdit && (
        <Button size="sm" onClick={save} disabled={saving}>
          {saving ? "Saving..." : "Save calling hours"}
        </Button>
      )}
    </div>
  );
}

function DoNotCallList({ canEdit }: { canEdit: boolean }) {
  const [items, setItems] = useState<DoNotCallEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState("");
  const [numbers, setNumbers] = useState("");
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const load = useCallback(async (pageIndex: number, query: string) => {
    const res = await listDoNotCallApiV1OrganizationsDoNotCallGet({
      query: { search: query || undefined, limit: PAGE_SIZE, offset: pageIndex * PAGE_SIZE },
    });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't load the do-not-call list"));
      return;
    }
    if (res.data) {
      setItems(res.data.items);
      setTotal(res.data.total);
    }
  }, []);

  useEffect(() => {
    load(page, search);
  }, [load, page, search]);

  const report = (added: number, invalid: string[]) => {
    if (invalid.length) {
      toast.warning(`Added ${added}. Skipped ${invalid.length} invalid: ${invalid.slice(0, 3).join(", ")}${invalid.length > 3 ? "..." : ""}`);
    } else {
      toast.success(added === 1 ? "Added 1 number" : `Added ${added} numbers`);
    }
  };

  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    // Spaces are part of numbers ("+91 98765 43210"); only commas,
    // semicolons and line breaks separate them.
    const phoneNumbers = numbers.split(/[,;\n]+/).map((n) => n.trim()).filter(Boolean);
    if (!phoneNumbers.length) return;
    setAdding(true);
    try {
      const res = await addDoNotCallApiV1OrganizationsDoNotCallPost({ body: { phone_numbers: phoneNumbers } });
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Couldn't add the numbers"));
        return;
      }
      report(res.data.added, res.data.invalid);
      setNumbers("");
      setPage(0);
      await load(0, search);
    } finally {
      setAdding(false);
    }
  };

  const importFile = async (file: File) => {
    setImporting(true);
    try {
      const res = await importDoNotCallApiV1OrganizationsDoNotCallImportPost({ body: { file } });
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Couldn't import the file"));
        return;
      }
      report(res.data.added, res.data.invalid);
      setPage(0);
      await load(0, search);
    } finally {
      setImporting(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const remove = async (entry: DoNotCallEntry) => {
    const res = await deleteDoNotCallApiV1OrganizationsDoNotCallEntryIdDelete({ path: { entry_id: entry.id } });
    if (res.error) {
      toast.error(detailFromError(res.error, "Couldn't remove the number"));
      return;
    }
    toast.success(`${entry.phone_number} can be called again`);
    await load(page, search);
  };

  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  return (
    <div className="space-y-4">
      <div>
        <Label>Do-not-call list</Label>
        <p className="text-sm text-muted-foreground">
          Campaigns skip these numbers and test calls to them are blocked. Callers who ask not to be called again are added automatically.
        </p>
      </div>

      {canEdit && (
      <form onSubmit={add} className="space-y-2">
        <Textarea
          value={numbers}
          onChange={(e) => setNumbers(e.target.value)}
          placeholder="+91 98765 43210, 9876543211 (comma-separated or one per line)"
          rows={2}
          aria-label="Numbers to add"
        />
        <div className="flex flex-wrap gap-2">
          <Button type="submit" size="sm" disabled={adding || !numbers.trim()}>
            {adding ? "Adding..." : "Add numbers"}
          </Button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void importFile(file);
            }}
          />
          <Button type="button" size="sm" variant="outline" onClick={() => fileInputRef.current?.click()} disabled={importing}>
            <Upload className="h-4 w-4" /> {importing ? "Importing..." : "Import CSV"}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          CSV: a phone_number column, or numbers in the first column. 10-digit numbers are treated as Indian (+91).
        </p>
      </form>
      )}

      <div className="relative">
        <Search className="absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
        <Input
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(0);
          }}
          placeholder="Search numbers"
          className="pl-8"
        />
      </div>

      <div className="space-y-1">
        {items.length === 0 ? (
          <p className="py-4 text-center text-sm text-muted-foreground">
            {search ? "No matching numbers." : "No numbers on the list yet."}
          </p>
        ) : (
          items.map((entry) => (
            <div key={entry.id} className="flex items-center justify-between gap-3 rounded-md border px-3 py-1.5">
              <div className="flex min-w-0 items-center gap-2">
                <span className="font-mono text-sm">{entry.phone_number}</span>
                <Badge variant="outline">{SOURCE_LABELS[entry.source] ?? entry.source}</Badge>
              </div>
              {canEdit && (
                <Button size="sm" variant="ghost" onClick={() => remove(entry)} aria-label={`Remove ${entry.phone_number}`}>
                  <Trash2 className="h-4 w-4" />
                </Button>
              )}
            </div>
          ))
        )}
      </div>

      {total > PAGE_SIZE && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            {total} numbers · page {page + 1} of {pages}
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>
              Previous
            </Button>
            <Button size="sm" variant="outline" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}

export function ComplianceSection() {
  const { user, loading: authLoading } = useAuth();
  const { can, loading: permissionsLoading } = usePermissions();
  if (authLoading || !user || permissionsLoading) {
    return <p className="text-sm text-muted-foreground">Loading...</p>;
  }
  return (
    <div className="space-y-8">
      {!can("compliance.manage") && (
        <p className="text-sm text-muted-foreground">
          View only. Supervisors, admins and the owner can change calling hours and the do-not-call list.
        </p>
      )}
      <CallingHours canEdit={can("compliance.manage")} />
      <DoNotCallList canEdit={can("compliance.manage")} />
    </div>
  );
}
