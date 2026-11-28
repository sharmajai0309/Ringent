import type { MarketingAuth } from "@/lib/marketing/auth-links";

import { JsonLd } from "./JsonLd";
import { MarketingShell } from "./MarketingShell";
import { AudiencePaths } from "./sections/AudiencePaths";
import { CallAnatomy } from "./sections/CallAnatomy";
import { DeveloperSection } from "./sections/DeveloperSection";
import { FaqSection } from "./sections/FaqSection";
import { FinalCta } from "./sections/FinalCta";
import { HomeHero } from "./sections/HomeHero";
import { IntegrationsSection } from "./sections/IntegrationsSection";
import { Lifecycle } from "./sections/Lifecycle";
import { OrgOverview } from "./sections/OrgOverview";
import { PlanMyAgentSection } from "./sections/PlanMyAgentSection";
import { PricingSummary } from "./sections/PricingSections";
import { ProviderStrip } from "./sections/ProviderStrip";
import { TelephonySection } from "./sections/TelephonySection";
import { TrustSection } from "./sections/TrustSection";
import { UseCases } from "./sections/UseCases";
import { VoiceDemos } from "./sections/VoiceDemos";
import { VoiceSection } from "./sections/VoiceSection";
import { WorkspacePreview } from "./sections/WorkspacePreview";

/** The public homepage, rendered at / for visitors who are not signed in. */
export function MarketingHome({ auth }: { auth: MarketingAuth }) {
  return (
    <MarketingShell auth={auth}>
      <JsonLd />
      <HomeHero startHref={auth.startHref} />
      <ProviderStrip />
      <WorkspacePreview />
      <AudiencePaths />
      <Lifecycle />
      <PlanMyAgentSection />
      <CallAnatomy />
      <VoiceSection />
      <VoiceDemos />
      <TelephonySection />
      <IntegrationsSection />
      <DeveloperSection compact />
      <OrgOverview />
      <UseCases />
      <TrustSection />
      <PricingSummary />
      <FaqSection />
      <FinalCta startHref={auth.startHref} />
    </MarketingShell>
  );
}
