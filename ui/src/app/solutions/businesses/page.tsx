import { FAQS } from "@/components/marketing/faq";
import { MarketingShell } from "@/components/marketing/MarketingShell";
import { ButtonLink } from "@/components/marketing/primitives";
import { FaqSection } from "@/components/marketing/sections/FaqSection";
import { FinalCta } from "@/components/marketing/sections/FinalCta";
import { Lifecycle } from "@/components/marketing/sections/Lifecycle";
import { PageHero } from "@/components/marketing/sections/PageHero";
import { BeforeYouStart, BusinessProblems } from "@/components/marketing/sections/PageSections";
import { PlanMyAgentSection } from "@/components/marketing/sections/PlanMyAgentSection";
import { UseCases } from "@/components/marketing/sections/UseCases";
import { ANCHORS } from "@/components/marketing/site-config";
import { CallConsole } from "@/components/marketing/visuals/CallConsole";
import { PHONE_STORE } from "@/components/marketing/visuals/scenarios";
import { signupHref } from "@/lib/account-type";
import { getMarketingAuth } from "@/lib/marketing/auth-links";
import { pageMetadata } from "@/lib/marketing/metadata";

export const metadata = pageMetadata({
  title: "Voice agents for businesses: answer calls without a call centre",
  description:
    "Describe your shop, clinic or service business and get a voice agent that answers common questions, takes callback details and records every call. No developer needed for the common setup.",
  path: "/solutions/businesses",
});

const BUSINESS_FAQ_IDS = ["coding", "test", "languages", "outbound", "unknown", "billing"];

export default async function BusinessesPage() {
  const auth = await getMarketingAuth();
  return (
    <MarketingShell auth={auth}>
      <PageHero
        eyebrow="For businesses"
        title="A phone agent for the calls you already get."
        description="Describe your business, review what the agent will say and test it in your browser. When you are ready, connect your phone provider and let it answer, and read what happened afterwards."
        actions={
          <>
            <ButtonLink href={signupHref(auth.startHref, "business")}>Start building</ButtonLink>
            <ButtonLink href={`#${ANCHORS.howItWorks}`} variant="secondary">
              See how it works
            </ButtonLink>
          </>
        }
        aside={<CallConsole scenario={PHONE_STORE} state="listening" />}
      />
      <BusinessProblems />
      <Lifecycle />
      <PlanMyAgentSection />
      <UseCases eyebrow="Who it is for" title="Retail, clinics, property, service and delivery." />
      <BeforeYouStart />
      <FaqSection items={FAQS.filter((faq) => BUSINESS_FAQ_IDS.includes(faq.id))} />
      <FinalCta startHref={signupHref(auth.startHref, "business")} />
    </MarketingShell>
  );
}
