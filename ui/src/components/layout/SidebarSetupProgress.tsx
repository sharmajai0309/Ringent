"use client";

import { useState } from "react";

import { ChecklistRow, useChecklist } from "@/components/business/SetupChecklist";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn } from "@/lib/utils";

const R = 9;
const CIRCUMFERENCE = 2 * Math.PI * R;

function Ring({ done, total }: { done: number; total: number }) {
  const fraction = total ? done / total : 0;
  return (
    <svg viewBox="0 0 24 24" className="size-6 shrink-0 -rotate-90" aria-hidden>
      <circle cx="12" cy="12" r={R} fill="none" strokeWidth="3" className="stroke-border" />
      <circle
        cx="12"
        cy="12"
        r={R}
        fill="none"
        strokeWidth="3"
        strokeLinecap="round"
        className="stroke-cta transition-[stroke-dashoffset] duration-300 motion-reduce:transition-none"
        strokeDasharray={CIRCUMFERENCE}
        strokeDashoffset={CIRCUMFERENCE * (1 - fraction)}
      />
    </svg>
  );
}

/** A small "Setup 2/5" ring in the sidebar that opens the remaining steps. Gone once setup is done. */
export function SidebarSetupProgress({ collapsed = false }: { collapsed?: boolean }) {
  const checklist = useChecklist();
  const [open, setOpen] = useState(false);
  if (!checklist || checklist.complete) return null;

  const required = checklist.items.filter((i) => i.required);
  const label = `Setup: ${checklist.required_done} of ${checklist.required_total} steps done`;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={label}
          className={cn(
            "flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-full border border-border/60 bg-muted/30 px-3 text-sm transition-colors hover:bg-muted/60",
            collapsed && "justify-center px-0",
          )}
        >
          <Ring done={checklist.required_done} total={checklist.required_total} />
          {!collapsed && (
            <span className="font-medium">
              {checklist.ready ? "Finish extras" : "Setup"}
              {!checklist.ready && (
                <span className="ml-1 text-muted-foreground">
                  {checklist.required_done}/{checklist.required_total}
                </span>
              )}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent side="right" align="end" className="w-80 p-3">
        <p className="px-2 pb-2 text-sm font-semibold">
          {checklist.ready ? "Make your agent even better" : "Get ready for your first caller"}
        </p>
        <ul className="space-y-1">
          {(checklist.ready ? checklist.items.filter((i) => !i.required) : required).map((item) => (
            <ChecklistRow key={item.key} item={item} />
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  );
}
