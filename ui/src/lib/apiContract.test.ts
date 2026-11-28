// @vitest-environment node

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

// (Kept outside src/client: the client generator empties that folder.)
// The generated client and the OpenAPI document the backend publishes must describe the
// same operations. A call the UI can make to a route the backend no longer has fails here,
// before it fails for a user.
const spec = JSON.parse(
    readFileSync(resolve(process.cwd(), "../docs/api-reference/openapi.json"), "utf8"),
);
const sdk = readFileSync(resolve(process.cwd(), "src/client/sdk.gen.ts"), "utf8");

const calls = [...sdk.matchAll(/\)\.(get|post|put|patch|delete)<[^\n]*?>\(\{\s*url: '([^']+)'/g)].map(
    (match) => ({ method: match[1], url: match[2] }),
);

describe("generated client against the backend OpenAPI document", () => {
    it("found the client's operations (the pattern itself is checked)", () => {
        expect(calls.length).toBeGreaterThan(200);
    });

    it("only calls routes and methods the backend publishes", () => {
        const missing = calls.filter(
            ({ method, url }) => !spec.paths[url] || !spec.paths[url][method],
        );
        expect(missing).toEqual([]);
    });

    it("does not call the same operation twice under different names", () => {
        const keys = calls.map(({ method, url }) => `${method} ${url}`);
        expect(new Set(keys).size).toBe(keys.length);
    });
});
