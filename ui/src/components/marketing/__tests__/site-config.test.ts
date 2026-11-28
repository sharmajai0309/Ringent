import { describe, expect, it } from "vitest";

import { MARKETING_PATHS } from "@/lib/marketing/routes";

import { ANCHORS, FOOTER_COLUMNS, NAV,type NavLink } from "../site-config";

function allLinks(): NavLink[] {
  const nav = NAV.flatMap((group) => (group.items ? group.items : group.href ? [{ label: group.label, href: group.href, external: group.external }] : []));
  const footer = FOOTER_COLUMNS.flatMap((column) => column.links);
  return [...nav, ...footer];
}

describe("marketing site config", () => {
  const anchors = new Set<string>(Object.values(ANCHORS));

  it("points every internal link at a real marketing page", () => {
    for (const link of allLinks().filter((l) => !l.external)) {
      const [path, fragment] = link.href.split("#");
      expect(MARKETING_PATHS, `${link.label} -> ${link.href}`).toContain(path);
      if (fragment) expect(anchors, `${link.label} anchor #${fragment}`).toContain(fragment);
    }
  });

  it("has no empty, hash-only or insecure links", () => {
    for (const link of allLinks()) {
      expect(link.href, link.label).not.toBe("");
      expect(link.href, link.label).not.toBe("#");
      if (link.external) expect(link.href, link.label).toMatch(/^(https:\/\/|mailto:)/);
    }
  });

  it("never links to the private source repository", () => {
    for (const link of allLinks()) {
      expect(link.href, link.label).not.toMatch(/github\.com\/eryon-ai\/ringent/);
    }
  });

  it("has no footer column without links", () => {
    for (const column of FOOTER_COLUMNS) expect(column.links.length, column.title).toBeGreaterThan(0);
  });
});
