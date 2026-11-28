import { readdirSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { isMarketingPath, MARKETING_PATHS } from "@/lib/marketing/routes";

describe("isMarketingPath", () => {
  it("matches the marketing pages, with or without a trailing slash", () => {
    for (const path of MARKETING_PATHS) {
      expect(isMarketingPath(path)).toBe(true);
      if (path !== "/") expect(isMarketingPath(`${path}/`)).toBe(true);
    }
  });

  it("does not match app routes or look-alikes", () => {
    for (const path of ["/workflow", "/overview", "/auth/login", "/billing", "/productx", "/product/x", "/pricing-admin", "", null, undefined]) {
      expect(isMarketingPath(path as string | null | undefined), String(path)).toBe(false);
    }
  });

  it("lists every page that lives in a marketing directory", () => {
    // A page added under a marketing directory without being registered in
    // MARKETING_PAGES would skip the public-path and marketing-layout handling.
    const appDir = join(__dirname, "../../../app");
    const found: string[] = [];
    const walk = (dir: string, route: string) => {
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        if (entry.isDirectory()) walk(join(dir, entry.name), `${route}/${entry.name}`);
        else if (entry.name === "page.tsx") found.push(route || "/");
      }
    };
    for (const segment of new Set(MARKETING_PATHS.filter((p) => p !== "/").map((p) => p.split("/")[1]))) {
      walk(join(appDir, segment), `/${segment}`);
    }
    expect(found.sort()).toEqual(MARKETING_PATHS.filter((p) => p !== "/").sort());
  });
});
