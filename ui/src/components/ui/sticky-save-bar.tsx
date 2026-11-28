import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";

/**
 * Sticks to the bottom of the viewport once a form has unsaved changes, so Save is
 * always in reach on a long form. Renders nothing while the form is clean.
 */
export function StickySaveBar({
  dirty,
  saving,
  canSave,
  onSave,
  onDiscard,
  saveLabel = "Save changes",
}: {
  dirty: boolean;
  saving: boolean;
  canSave: boolean;
  onSave: () => void;
  onDiscard: () => void;
  saveLabel?: string;
}) {
  if (!dirty) return null;
  return (
    <div className="sticky bottom-0 z-30 -mx-6 border-t border-border/60 bg-background/90 px-6 py-3 backdrop-blur supports-[backdrop-filter]:bg-background/70">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p role="status" className="flex items-center gap-2 text-sm font-medium">
          <span className="h-2 w-2 rounded-full bg-amber-500" aria-hidden />
          Unsaved changes
        </p>
        <div className="flex gap-3">
          <Button variant="outline" onClick={onDiscard} disabled={saving} className="min-h-11">
            Discard
          </Button>
          <Button onClick={onSave} disabled={!canSave} className="min-h-11">
            {saving && <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />}
            {saveLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
