import { MarketingShell } from "@/components/marketing/MarketingShell";
import { ButtonLink } from "@/components/marketing/primitives";
import { CallAnatomy } from "@/components/marketing/sections/CallAnatomy";
import { FinalCta } from "@/components/marketing/sections/FinalCta";
import { IntegrationsSection } from "@/components/marketing/sections/IntegrationsSection";
import { OrgOverview } from "@/components/marketing/sections/OrgOverview";
import { PageHero } from "@/components/marketing/sections/PageHero";
import { PlanMyAgentSection } from "@/components/marketing/sections/PlanMyAgentSection";
import { TelephonySection } from "@/components/marketing/sections/TelephonySection";
import { VoiceSection } from "@/components/marketing/sections/VoiceSection";
import { WorkspacePreview } from "@/components/marketing/sections/WorkspacePreview";
import { ANCHORS } from "@/components/marketing/site-config";
import { CallConsole } from "@/components/marketing/visuals/CallConsole";
import { CLINIC } from "@/components/marketing/visuals/scenarios";
import { getMarketingAuth } from "@/lib/marketing/auth-links";
import { pageMetadata } from "@/lib/marketing/metadata";

export const metadata = pageMetadata({
  title: "Platform: how Ringent voice agents work",
  description:
    "Plan an agent from a business description, tune the voice and language, connect your phone provider and review every call. How the Ringent platform fits together.",
  path: "/product",
});

export default async function ProductPage() {
  const auth = await getMarketingAuth();
  return (
    <MarketingShell auth={auth}>
      <PageHero
        eyebrow="Platform"
        title="One platform for every voice call."
        description="From the first description of your business to the transcript of the last call: planning, voice, telephony, integrations and review, in one place."
        actions={
          <>
            <ButtonLink href={auth.startHref}>Start building</ButtonLink>
            <ButtonLink href={`#${ANCHORS.planMyAgent}`} variant="secondary">
              See Plan My Agent
            </ButtonLink>
          </>
        }
        aside={<CallConsole scenario={CLINIC} state="listening" />}
      />
      <PlanMyAgentSection />
      <CallAnatomy />
      <VoiceSection />
      <TelephonySection />
      <IntegrationsSection />
      <WorkspacePreview id={ANCHORS.callReview} />
      <OrgOverview />
      <FinalCta startHref={auth.startHref} />
    </MarketingShell>
  );
}
