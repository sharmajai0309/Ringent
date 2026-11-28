import { CodeBlock } from "@/components/marketing/CodeBlock";
import { MarketingShell } from "@/components/marketing/MarketingShell";
import { ButtonLink } from "@/components/marketing/primitives";
import { DeveloperSection } from "@/components/marketing/sections/DeveloperSection";
import { FinalCta } from "@/components/marketing/sections/FinalCta";
import { PageHero } from "@/components/marketing/sections/PageHero";
import {
  McpSection,
  PipelineControl,
  SelfHostingSection,
} from "@/components/marketing/sections/PageSections";
import { TrustSection } from "@/components/marketing/sections/TrustSection";
import { ANCHORS, docsUrl } from "@/components/marketing/site-config";
import { DEVELOPER_SNIPPETS } from "@/components/marketing/snippets";
import { signupHref } from "@/lib/account-type";
import { getMarketingAuth } from "@/lib/marketing/auth-links";
import { pageMetadata } from "@/lib/marketing/metadata";

export const metadata = pageMetadata({
  title: "Developers: voice agent API, SDKs and MCP",
  description:
    "Build voice agents in code with the Ringent REST API, Python and TypeScript SDKs and MCP server. Bring your own model, speech and voice providers, or self-host the open-source platform.",
  path: "/developers",
});

export default async function DevelopersPage() {
  const auth = await getMarketingAuth();
  const python = DEVELOPER_SNIPPETS[0];
  const sdkDocs = docsUrl("sdks/introduction");
  return (
    <MarketingShell auth={auth}>
      <PageHero
        eyebrow="Developers"
        title="Voice infrastructure you can build on."
        description="Build workflows in code, choose your own language model, speech and voice providers, and run agents on the hosted platform or your own servers."
        actions={
          <>
            <ButtonLink href={`#${ANCHORS.sdks}`}>See code examples</ButtonLink>
            {sdkDocs ? (
              <ButtonLink href={sdkDocs} variant="secondary" external>
                Read the SDK docs
              </ButtonLink>
            ) : (
              <ButtonLink href={signupHref(auth.startHref, "developer")} variant="secondary">
                Start building
              </ButtonLink>
            )}
          </>
        }
        aside={<CodeBlock code={python.code} language={python.language} caption={python.caption} />}
      />
      <DeveloperSection />
      <PipelineControl />
      <McpSection />
      <SelfHostingSection />
      <TrustSection showDeploymentLink={false} />
      <FinalCta
        startHref={signupHref(auth.startHref, "developer")}
        title="Build the first agent in an afternoon."
        description="Create a workspace, generate an API key and try the examples above against your own agents."
      />
    </MarketingShell>
  );
}
