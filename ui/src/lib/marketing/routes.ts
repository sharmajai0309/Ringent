// Public marketing routes. Single source of truth for the pages themselves, the
// sitemap, the nav/footer link checks, and the app shell's "no sidebar" rule.
//
// None of these paths collide with an app route (see src/app); keep it that way
// when adding a page here.

export const MARKETING_PAGES = [
  { path: "/", priority: 1 },
  { path: "/product", priority: 0.8 },
  { path: "/solutions/businesses", priority: 0.8 },
  { path: "/developers", priority: 0.8 },
  { path: "/enterprise", priority: 0.7 },
  { path: "/pricing", priority: 0.7 },
] as const;

/**
 * Request header set by middleware: "1" on the marketing pages, "0" elsewhere.
 * The root layout reads it to render the marketing pages without the app's
 * client-side providers (see src/app/layout.tsx).
 */
export const MARKETING_HEADER = "x-rs-marketing";

export const MARKETING_PATHS: readonly string[] = MARKETING_PAGES.map((p) => p.path);

export function isMarketingPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return MARKETING_PATHS.includes(pathname.replace(/(.)\/$/, "$1"));
}
