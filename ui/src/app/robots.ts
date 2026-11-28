import type { MetadataRoute } from "next";

import { SITE_URL } from "@/lib/marketing/metadata";
import { MARKETING_PATHS } from "@/lib/marketing/routes";

// Only the public marketing pages are meant to be crawled. Everything else in
// this app is behind sign-in, so the rest of the site is disallowed by default.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: [...MARKETING_PATHS.map((path) => (path === "/" ? "/$" : path)), "/og"],
        disallow: "/",
      },
    ],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
