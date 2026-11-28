import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { highlight } from "../CodeBlock";
import { DEVELOPER_SNIPPETS } from "../snippets";

describe("highlight", () => {
  it("never drops or changes any character of the snippet", () => {
    for (const snippet of DEVELOPER_SNIPPETS) {
      const { container } = render(<code>{highlight(snippet.code, snippet.language)}</code>);
      expect(container.textContent, snippet.id).toBe(snippet.code);
    }
  });

  it("renders markup-looking text as text, not as HTML", () => {
    const code = 'x = "<script>alert(1)</script>"  # <b>note</b>';
    const { container } = render(<code>{highlight(code, "python")}</code>);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    expect(container.textContent).toBe(code);
  });
});
