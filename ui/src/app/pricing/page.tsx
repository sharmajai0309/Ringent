import { FAQS } from "@/components/marketing/faq";
import { MarketingShell } from "@/components/marketing/MarketingShell";
import { ButtonLink } from "@/components/marketing/primitives";
import { FaqSection } from "@/components/marketing/sections/FaqSection";
import { FinalCta } from "@/components/marketing/sections/FinalCta";
import { PageHero } from "@/components/marketing/sections/PageHero";
import { BillingExplained, PricingSummary } from "@/components/marketing/sections/PricingSections";
import { getMarketingAuth } from "@/lib/marketing/auth-links";
import { pageMetadata } from "@/lib/marketing/metadata";

export const metadata = pageMetadata({
  title: "Pricing: prepaid wallet, billed per second",
  description:
    "Ringent bills call time per second from a prepaid wallet topped up with Razorpay. See who bills what: Ringent, your phone provider and your model providers.",
  path: "/pricing",
});

const PRICING_FAQ_IDS = ["billing", "models", "self-host"];

export default async function PricingPage() {
  const auth = await getMarketingAuth();
  return (
    <MarketingShell auth={auth}>
      <PageHero
        eyebrow="Pricing"
        title="Pay for call time. See the rate before you add credit."
        description="Ringent uses a prepaid wallet and charges per second of call time. The per-minute rate is shown on the Billing page inside the app, so there is nothing to guess on this page."
        actions={
          <>
            <ButtonLink href={auth.startHref}>Start building</ButtonLink>
          </>
        }
      />
      <PricingSummary />
      <BillingExplained />
      <FaqSection items={FAQS.filter((faq) => PRICING_FAQ_IDS.includes(faq.id))} />
      <FinalCta startHref={auth.startHref} />
    </MarketingShell>
  );
}
