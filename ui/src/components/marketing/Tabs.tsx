"use client";

import { type KeyboardEvent, type ReactNode, useRef, useState } from "react";

import { cn } from "@/lib/utils";

function slugify(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

export interface TabItem {
  id: string;
  label: string;
  content: ReactNode;
}

/**
 * Accessible tabs (WAI-ARIA tabs pattern): one tab stop for the list, arrow keys
 * / Home / End move between tabs, and the visible panel is the one the selected
 * tab controls. Panel content is passed in from server components.
 */
export function Tabs({
  tabs,
  label,
  className,
  listClassName,
  panelClassName,
}: {
  tabs: TabItem[];
  label: string;
  className?: string;
  listClassName?: string;
  panelClassName?: string;
}) {
  const [active, setActive] = useState(0);
  // Ids come from the label, not useId(): these tabs are server-rendered, and
  // a useId() value that differs between the server and the browser makes React
  // report a hydration mismatch on every id and aria attribute. Labels on one
  // page are unique, so the ids are too.
  const baseId = `tabs-${slugify(label)}`;
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function focusTab(index: number) {
    const next = (index + tabs.length) % tabs.length;
    setActive(next);
    refs.current[next]?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    switch (event.key) {
      case "ArrowRight":
      case "ArrowDown":
        event.preventDefault();
        focusTab(index + 1);
        break;
      case "ArrowLeft":
      case "ArrowUp":
        event.preventDefault();
        focusTab(index - 1);
        break;
      case "Home":
        event.preventDefault();
        focusTab(0);
        break;
      case "End":
        event.preventDefault();
        focusTab(tabs.length - 1);
        break;
    }
  }

  return (
    <div className={className}>
      <div role="tablist" aria-label={label} className={cn("flex flex-wrap gap-1", listClassName)}>
        {tabs.map((tab, index) => {
          const selected = index === active;
          return (
            <button
              key={tab.id}
              ref={(node) => {
                refs.current[index] = node;
              }}
              id={`${baseId}-tab-${tab.id}`}
              role="tab"
              type="button"
              aria-selected={selected}
              aria-controls={`${baseId}-panel-${tab.id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => setActive(index)}
              onKeyDown={(event) => onKeyDown(event, index)}
              className={cn(
                "min-h-11 rounded-lg px-4 text-[14px] font-medium transition-colors",
                selected
                  ? "bg-rs-elevated text-rs-text ring-1 ring-rs-border-strong"
                  : "text-rs-text-2 hover:text-rs-text",
              )}
            >
              {tab.label}
            </button>
          );
        })}
      </div>
      {tabs.map((tab, index) => (
        <div
          key={tab.id}
          id={`${baseId}-panel-${tab.id}`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-${tab.id}`}
          hidden={index !== active}
          tabIndex={0}
          className={panelClassName}
        >
          {tab.content}
        </div>
      ))}
    </div>
  );
}
