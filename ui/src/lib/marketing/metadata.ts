import type { Metadata } from "next";

// Public origin used for canonical and Open Graph URLs. NEXT_PUBLIC_APP_URL is
// the deployment's own URL; the fallback is the hosted app's address.
export const SITE_URL = (process.env.NEXT_PUBLIC_APP_URL?.trim() || "https://app.ringent.in").replace(
  /\/+$/,
  "",
);

export const SITE_NAME = "Ringent";

export function pageMetadata({
  title,
  description,
  path,
}: {
  title: string;
  description: string;
  path: string;
}): Metadata {
  return {
    metadataBase: new URL(SITE_URL),
    title,
    description,
    alternates: { canonical: path },
    robots: { index: true, follow: true },
    openGraph: {
      title,
      description,
      url: path,
      siteName: SITE_NAME,
      type: "website",
      images: [{ url: "/og", width: 1200, height: 630, alt: "Ringent: voice agents for business phone calls" }],
    },
    twitter: { card: "summary_large_image", title, description, images: ["/og"] },
  };
}
