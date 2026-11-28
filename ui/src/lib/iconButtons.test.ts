import fs from "node:fs";
import path from "node:path";

import ts from "typescript";
import { describe, expect, it } from "vitest";

// Icon-only buttons (size="icon") must have a name a screen reader can say.
// Allowed: the two superadmin buttons whose <Image alt> names them, and the calendar wrapper.
const ALLOWED = ["app/superadmin/runs/page.tsx", "components/ui/calendar.tsx"];
const SRC = path.resolve(__dirname, "..");

function files(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(dir, e.name);
    if (e.isDirectory()) return /^(client|marketing|node_modules)$/.test(e.name) ? [] : files(p);
    return p.endsWith(".tsx") && !p.includes(".test.") ? [p] : [];
  });
}

function unlabelled(file: string): number[] {
  const src = fs.readFileSync(file, "utf8");
  const sf = ts.createSourceFile(file, src, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const lines: number[] = [];
  const visit = (n: ts.Node) => {
    if (ts.isJsxElement(n) || ts.isJsxSelfClosingElement(n)) {
      const open = ts.isJsxElement(n) ? n.openingElement : n;
      const tag = open.tagName.getText();
      if (tag === "Button" || tag === "button") {
        const attrs = new Map<string, string>();
        open.attributes.properties.forEach((a) => {
          if (ts.isJsxAttribute(a)) attrs.set(a.name.getText(), a.initializer ? a.initializer.getText() : "true");
        });
        const body = ts.isJsxElement(n) ? n.children.map((c) => c.getText()).join("") : "";
        const named = attrs.has("aria-label") || attrs.has("aria-labelledby") || attrs.has("title") || /sr-only/.test(body);
        if (attrs.get("size") === '"icon"' && !named) lines.push(sf.getLineAndCharacterOfPosition(n.getStart()).line + 1);
      }
    }
    ts.forEachChild(n, visit);
  };
  visit(sf);
  return lines;
}

describe("icon-only buttons", () => {
  it("all have an accessible name", () => {
    const bad = files(SRC)
      .map((f) => ({ f: path.relative(SRC, f), lines: unlabelled(f) }))
      .filter((r) => r.lines.length && !ALLOWED.includes(r.f))
      .map((r) => `${r.f}:${r.lines.join(",")}`);
    expect(bad).toEqual([]);
  });
});
