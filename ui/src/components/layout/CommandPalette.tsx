"use client";

import { Search } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { usePermissions } from "@/context/PermissionsContext";
import { isNavItemVisible } from "@/lib/account-type";

import { NAV_SECTIONS } from "./AppSidebar";

export const OPEN_PALETTE_EVENT = "open-command-palette";

type Entry = { title: string; url: string; group: string };

/** Ctrl or Cmd + K: jump to any page the menu would show this user. */
export function CommandPalette() {
  const router = useRouter();
  const { can, accountType } = usePermissions();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const entries = useMemo<Entry[]>(() => {
    const pages = NAV_SECTIONS.flatMap((section) =>
      section.items
        .filter(
                (item) =>
                    (!item.requires || can(item.requires)) &&
                    (!item.requiresAny || can(...item.requiresAny)) &&
                    isNavItemVisible(accountType, item.url)
            )
        .map((item) => ({ title: item.title, url: item.url, group: section.label ?? "GO TO" })),
    );
    return can("agents.edit") ? [{ title: "Create agent", url: "/workflow/create", group: "ACTIONS" }, ...pages] : pages;
  }, [can, accountType]);

  const results = entries.filter((e) => e.title.toLowerCase().includes(query.trim().toLowerCase()));

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setOpen((o) => !o);
      }
    };
    const onOpen = () => setOpen(true);
    window.addEventListener("keydown", onKey);
    window.addEventListener(OPEN_PALETTE_EVENT, onOpen);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener(OPEN_PALETTE_EVENT, onOpen);
    };
  }, []);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActive(0);
      // The dialog skips its own autofocus, so focus the field once it has mounted.
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open]);

  const go = (entry: Entry | undefined) => {
    if (!entry) return;
    setOpen(false);
    router.push(entry.url);
  };

  const onInputKey = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, results.length - 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      go(results[active]);
    }
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="top-[20%] translate-y-0 gap-0 p-0 sm:max-w-lg">
        <DialogTitle className="sr-only">Search pages and actions</DialogTitle>
        <DialogDescription className="sr-only">Type to filter, use the arrow keys, press Enter to open.</DialogDescription>
        <div className="flex items-center gap-2 border-b pl-4 pr-12">
          <Search className="h-4 w-4 text-muted-foreground" aria-hidden />
          <input
            ref={inputRef}
            role="combobox"
            aria-expanded
            aria-controls="command-palette-list"
            aria-activedescendant={results[active] ? `command-palette-${active}` : undefined}
            aria-label="Search pages and actions"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActive(0);
            }}
            onKeyDown={onInputKey}
            placeholder="Go to a page or start an action…"
            className="h-12 w-full bg-transparent text-sm outline-none placeholder:text-muted-foreground"
          />
        </div>
        <ul id="command-palette-list" role="listbox" className="max-h-72 overflow-auto p-2">
          {results.length === 0 ? (
            <li className="px-3 py-6 text-center text-sm text-muted-foreground">Nothing matches “{query}”.</li>
          ) : (
            results.map((entry, i) => (
              <li
                key={entry.url + entry.title}
                id={`command-palette-${i}`}
                role="option"
                aria-selected={i === active}
                onMouseEnter={() => setActive(i)}
                onClick={() => go(entry)}
                className="flex min-h-11 cursor-pointer items-center justify-between rounded-md px-3 text-sm aria-selected:bg-accent"
              >
                <span>{entry.title}</span>
                <span className="text-xs text-muted-foreground">{entry.group}</span>
              </li>
            ))
          )}
        </ul>
      </DialogContent>
    </Dialog>
  );
}
