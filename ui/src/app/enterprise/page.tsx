import { MarketingShell } from "@/components/marketing/MarketingShell";
import { ButtonLink } from "@/components/marketing/primitives";
import { FinalCta } from "@/components/marketing/sections/FinalCta";
import { IntegrationsSection } from "@/components/marketing/sections/IntegrationsSection";
import { OrgDiagram } from "@/components/marketing/sections/OrgOverview";
import { PageHero } from "@/components/marketing/sections/PageHero";
import { GovernanceSection } from "@/components/marketing/sections/PageSections";
import { RolesMatrix } from "@/components/marketing/sections/RolesMatrix";
import { EXTERNAL_LINKS } from "@/components/marketing/site-config";
import { signupHref } from "@/lib/account-type";
import { getMarketingAuth } from "@/lib/marketing/auth-links";
import { pageMetadata } from "@/lib/marketing/metadata";

export const metadata = pageMetadata({
  title: "Enterprise: manage voice agents across your organisation",
  description:
    "Run several voice agents in one workspace with role-based permissions, an audit log, defined call outcomes and the option to self-host.",
  path: "/enterprise",
});

export default async function EnterprisePage() {
  const auth = await getMarketingAuth();
  const contact = EXTERNAL_LINKS.support;
  return (
    <MarketingShell auth={auth}>
      <PageHero
        eyebrow="Enterprise"
        title="One organisation. Multiple agents. Clear ownership."
        description="Run separate voice agents for different teams in one workspace, give each person the access their role needs and keep every call's record in one place."
        actions={
          // "Talk to the team" only exists when a support email is configured
          // (NEXT_PUBLIC_SUPPORT_EMAIL); there is no contact form to fake.
          contact ? (
            <>
              <ButtonLink href={contact}>Talk to the team</ButtonLink>
              <ButtonLink href={signupHref(auth.startHref, "enterprise")} variant="secondary">
                Start building
              </ButtonLink>
            </>
          ) : (
            <ButtonLink href={signupHref(auth.startHref, "enterprise")}>Start building</ButtonLink>
          )
        }
        aside={<OrgDiagram />}
      />
      <RolesMatrix />
      <GovernanceSection />
      <IntegrationsSection />
      <FinalCta
        startHref={signupHref(auth.startHref, "enterprise")}
        title="Bring your voice operations under one roof."
        description="Start with one agent, add teammates with the right roles and expand from there."
      />
    </MarketingShell>
  );
}
