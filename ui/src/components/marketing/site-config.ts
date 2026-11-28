import { BRAND_DOCS_URL, BRAND_SUPPORT_EMAIL } from "@/lib/brand";

// Everything the public marketing pages link to lives here, so the header, the
// footer and the in-page calls to action cannot drift apart. Internal hrefs must
// be a path in MARKETING_PAGES (optionally with an #anchor from ANCHORS); the
// site-config test enforces that.

/**
 * Documentation link, or null when no docs site is configured.
 *
 * Follows the app's own rule (see app/overview): docs links appear only when
 * NEXT_PUBLIC_DOCS_URL is set. There is deliberately no fallback to the source
 * repository, which is private and would give public visitors a dead link.
 * `path` is the docs page without an extension, e.g. "sdks/introduction".
 */
export function docsUrl(path = ""): string | null {
  if (!BRAND_DOCS_URL) return null;
  const clean = path.replace(/^\/+|\/+$/g, "");
  const base = BRAND_DOCS_URL.replace(/\/+$/, "");
  return clean ? `${base}/${clean}` : base;
}

export const EXTERNAL_LINKS = {
  githubOrg: "https://github.com/eryon-ai",
  linkedin: "https://linkedin.com/company/ringent",
  privacy: "https://ringent.in/privacy-policy",
  terms: "https://ringent.in/terms-of-service",
  company: "https://ringent.in",
  /** mailto: link to NEXT_PUBLIC_SUPPORT_EMAIL, or null when none is configured. */
  support: BRAND_SUPPORT_EMAIL ? `mailto:${BRAND_SUPPORT_EMAIL}` : null,
} as const;

/** In-page section ids, shared by the nav links and the sections they point at. */
export const ANCHORS = {
  howItWorks: "how-it-works",
  planMyAgent: "plan-my-agent",
  voice: "voice-and-language",
  telephony: "telephony-and-workflows",
  integrations: "integrations",
  callReview: "call-review",
  sdks: "sdks",
  mcp: "mcp",
  selfHosting: "self-hosting",
  retail: "retail",
  clinics: "clinics",
  realEstate: "real-estate",
  service: "service-centres",
  logistics: "logistics",
} as const;

export interface NavLink {
  label: string;
  href: string;
  description?: string;
  external?: boolean;
}

export interface NavGroup {
  label: string;
  /** Top-level href. Groups with `items` open a menu instead of navigating. */
  href?: string;
  external?: boolean;
  items?: NavLink[];
}

export const NAV: NavGroup[] = [
  {
    label: "Product",
    items: [
      { label: "Platform overview", href: "/product", description: "How the pieces fit together" },
      { label: "Plan My Agent", href: `/product#${ANCHORS.planMyAgent}`, description: "From a business description to a call flow" },
      { label: "Voice and language", href: `/product#${ANCHORS.voice}`, description: "Hindi, Hinglish and English" },
      { label: "Telephony and workflows", href: `/product#${ANCHORS.telephony}`, description: "Inbound, outbound and call flows" },
      { label: "Integrations", href: `/product#${ANCHORS.integrations}`, description: "CRM, calendar, WhatsApp, transfer" },
      { label: "Call review", href: `/product#${ANCHORS.callReview}`, description: "Recordings, transcripts, outcomes" },
    ],
  },
  {
    label: "Solutions",
    items: [
      { label: "For businesses", href: "/solutions/businesses", description: "Set up without a developer" },
      { label: "Retail and showrooms", href: `/solutions/businesses#${ANCHORS.retail}` },
      { label: "Clinics and appointments", href: `/solutions/businesses#${ANCHORS.clinics}` },
      { label: "Real estate", href: `/solutions/businesses#${ANCHORS.realEstate}` },
      { label: "Service centres", href: `/solutions/businesses#${ANCHORS.service}` },
      { label: "Delivery and logistics", href: `/solutions/businesses#${ANCHORS.logistics}` },
    ],
  },
  {
    label: "Developers",
    items: [
      { label: "Developer platform", href: "/developers", description: "APIs, SDKs and your own models" },
      { label: "REST API and SDKs", href: `/developers#${ANCHORS.sdks}`, description: "Python and TypeScript" },
      { label: "MCP server", href: `/developers#${ANCHORS.mcp}`, description: "Connect AI assistants to your workspace" },
      { label: "Self-hosting", href: `/developers#${ANCHORS.selfHosting}`, description: "Run it on your own infrastructure" },
      ...(docsUrl()
        ? [{ label: "Documentation", href: docsUrl() as string, external: true, description: "Guides and API reference" }]
        : []),
    ],
  },
  { label: "Enterprise", href: "/enterprise" },
  { label: "Pricing", href: "/pricing" },
  ...(docsUrl() ? [{ label: "Docs", href: docsUrl() as string, external: true }] : []),
];

/** A link that only exists when its destination does (docs, support email). */
function maybe(label: string, href: string | null): NavLink[] {
  return href ? [{ label, href, external: true }] : [];
}

export const FOOTER_COLUMNS: { title: string; links: NavLink[] }[] = [
  {
    title: "Product",
    links: [
      { label: "Platform", href: "/product" },
      { label: "Plan My Agent", href: `/product#${ANCHORS.planMyAgent}` },
      { label: "Voice and language", href: `/product#${ANCHORS.voice}` },
      { label: "Telephony", href: `/product#${ANCHORS.telephony}` },
      { label: "Pricing", href: "/pricing" },
    ],
  },
  {
    title: "Solutions",
    links: [
      { label: "For businesses", href: "/solutions/businesses" },
      { label: "Retail and showrooms", href: `/solutions/businesses#${ANCHORS.retail}` },
      { label: "Clinics", href: `/solutions/businesses#${ANCHORS.clinics}` },
      { label: "Real estate", href: `/solutions/businesses#${ANCHORS.realEstate}` },
      { label: "Enterprise", href: "/enterprise" },
    ],
  },
  {
    title: "Developers",
    links: [
      { label: "Developer platform", href: "/developers" },
      { label: "SDKs and API", href: `/developers#${ANCHORS.sdks}` },
      { label: "MCP server", href: `/developers#${ANCHORS.mcp}` },
      { label: "Self-hosting", href: `/developers#${ANCHORS.selfHosting}` },
    ],
  },
  {
    title: "Resources",
    links: [
      ...maybe("Documentation", docsUrl()),
      ...maybe("Telephony guides", docsUrl("integrations/telephony/overview")),
      ...maybe("Contact", EXTERNAL_LINKS.support),
    ],
  },
  {
    title: "Company",
    links: [
      { label: "ringent.in", href: EXTERNAL_LINKS.company, external: true },
      { label: "GitHub", href: EXTERNAL_LINKS.githubOrg, external: true },
      { label: "LinkedIn", href: EXTERNAL_LINKS.linkedin, external: true },
    ],
  },
  {
    title: "Legal",
    links: [
      { label: "Privacy policy", href: EXTERNAL_LINKS.privacy, external: true },
      { label: "Terms of service", href: EXTERNAL_LINKS.terms, external: true },
    ],
  },
].filter((column) => column.links.length > 0);

export const SUPPORTED_TELEPHONY = [
  "Twilio",
  "Plivo",
  "Exotel",
  "Vobiz",
  "Telnyx",
  "Vonage",
  "Cloudonix",
  "Asterisk ARI",
] as const;
