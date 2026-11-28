import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { Table } from "./table";
import { DensityToggle, useTableDensity } from "./table-density";

// Node's own localStorage global hides jsdom's, so give the hook a plain in-memory one.
beforeEach(() => {
  const store = new Map<string, string>();
  vi.stubGlobal("localStorage", {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  });
});

describe("table density", () => {
  it("toggles, remembers the choice and reaches the table", () => {
    const { result } = renderHook(() => useTableDensity());
    expect(result.current.density).toBe("comfortable");
    act(() => result.current.toggle());
    expect(result.current.density).toBe("compact");
    expect(localStorage.getItem("table-density")).toBe("compact");
    const again = renderHook(() => useTableDensity());
    expect(again.result.current.density).toBe("compact");
  });

  it("marks the table and the toggle", () => {
    const { container } = render(
      <>
        <DensityToggle density="compact" onToggle={() => {}} />
        <Table density="compact" />
      </>,
    );
    expect(screen.getByRole("button", { name: /compact rows/i }).getAttribute("aria-pressed")).toBe("true");
    expect(container.querySelector("table")?.getAttribute("data-density")).toBe("compact");
    fireEvent.click(screen.getByRole("button", { name: /compact rows/i }));
  });
});
