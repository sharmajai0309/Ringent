import { readFile } from "node:fs/promises";
import path from "node:path";

import { ImageResponse } from "next/og";

// Social-sharing card for the public marketing pages (referenced from
// src/lib/marketing/metadata.ts). Static content only: no request data, so it
// is safe to serve to anyone and to cache.
export const dynamic = "force-static";

export async function GET() {
  const logo = await readFile(path.join(process.cwd(), "public", "ringent-logo-inverse.png"));
  const logoSrc = `data:image/png;base64,${logo.toString("base64")}`;
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          background: "#0b0b0b",
          color: "#f5f3ef",
          padding: "72px 80px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 20 }}>
          {/* eslint-disable-next-line @next/next/no-img-element, jsx-a11y/alt-text */}
          <img src={logoSrc} width={234} height={64} />
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          <div style={{ display: "flex", fontSize: 96, fontWeight: 800, letterSpacing: -3, lineHeight: 1.02 }}>
            Your business, answered.
          </div>
          <div style={{ display: "flex", fontSize: 34, color: "#a6a6a6", lineHeight: 1.35, maxWidth: 940 }}>
            Voice agents that answer and make business calls in Hindi, Hinglish and English.
          </div>
        </div>
      </div>
    ),
    { width: 1200, height: 630 },
  );
}
