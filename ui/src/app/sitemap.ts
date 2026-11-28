import type { MetadataRoute } from "next";

import { SITE_URL } from "@/lib/marketing/metadata";
import { MARKETING_PAGES } from "@/lib/marketing/routes";

export default function sitemap(): MetadataRoute.Sitemap {
  return MARKETING_PAGES.map((page) => ({
    url: page.path === "/" ? SITE_URL : `${SITE_URL}${page.path}`,
    changeFrequency: "monthly",
    priority: page.priority,
  }));
}
