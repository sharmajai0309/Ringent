import { SITE_NAME, SITE_URL } from "@/lib/marketing/metadata";

/**
 * Structured data for the homepage. Only facts that are true and public: the
 * name, URL and what the software is. No price, rating, address or review data.
 */
export function JsonLd() {
  const data = {
    "@context": "https://schema.org",
    "@graph": [
      {
        "@type": "Organization",
        name: SITE_NAME,
        url: SITE_URL,
        logo: `${SITE_URL}/ringent-mark.png`,
        sameAs: ["https://github.com/eryon-ai", "https://linkedin.com/company/ringent"],
      },
      {
        "@type": "SoftwareApplication",
        name: SITE_NAME,
        url: SITE_URL,
        applicationCategory: "BusinessApplication",
        operatingSystem: "Web",
        description:
          "Build voice agents that answer and make business phone calls in Hindi, Hinglish or English.",
      },
    ],
  };
  // "<" is escaped so no value can close the script element early.
  const json = JSON.stringify(data).replace(/</g, "\\u003c");
  return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: json }} />;
}
