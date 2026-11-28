"use client";

import { Rows3 } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";

type Density = "comfortable" | "compact";
const KEY = "table-density";

/** The chosen row density, remembered in this browser. */
export function useTableDensity() {
  const [density, setDensity] = useState<Density>("comfortable");

  useEffect(() => {
    try {
      if (localStorage.getItem(KEY) === "compact") setDensity("compact");
    } catch {
      // storage blocked: keep the default
    }
  }, []);

  const toggle = () =>
    setDensity((d) => {
      const next = d === "compact" ? "comfortable" : "compact";
      try {
        localStorage.setItem(KEY, next);
      } catch {
        // storage blocked: the choice lasts for this visit only
      }
      return next;
    });

  return { density, toggle };
}

export function DensityToggle({ density, onToggle }: { density: Density; onToggle: () => void }) {
  return (
    <Button variant="outline" size="sm" onClick={onToggle} aria-pressed={density === "compact"}>
      <Rows3 className="mr-2 h-4 w-4" aria-hidden />
      Compact rows
    </Button>
  );
}
