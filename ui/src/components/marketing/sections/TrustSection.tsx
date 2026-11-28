import { DocsLink } from "../DocsLink";
import { Container, Section, SectionHeader, TextLink } from "../primitives";

const ITEMS = [
  {
    title: "Your provider keys",
    body: "Bring your own API keys for models, speech and voice. They are used for your calls and are masked when shown back to you in the app.",
  },
  {
    title: "Your choice of providers",
    body: "Swap the language model, transcription or voice for an agent without rebuilding its call flow.",
  },
  {
    title: "Permissions and an audit log",
    body: "Role-based access for the whole team, and an audit log of changes for owners and admins.",
  },
  {
    title: "Your infrastructure, if you prefer",
    body: "Run the platform yourself with Docker and keep recordings and transcripts in storage you control.",
  },
];

export function TrustSection({ showDeploymentLink = true }: { showDeploymentLink?: boolean }) {
  return (
    <Section tone="base">
      <Container>
        <SectionHeader
          eyebrow="Trust and control"
          title="A platform you can operate on your terms."
          description="No black box between you and your calls. These are the controls that exist today."
        />
        <div className="mt-14 grid gap-px overflow-hidden rounded-2xl border border-rs-border bg-rs-border sm:grid-cols-2 lg:grid-cols-4 [&>*]:min-w-0">
          {ITEMS.map((item) => (
            <div key={item.title} className="bg-rs-surface p-6">
              <h3 className="font-rs-display text-[17px] font-semibold text-rs-text">{item.title}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-rs-text-2">{item.body}</p>
            </div>
          ))}
        </div>
        {showDeploymentLink ? (
          <div className="mt-8 flex flex-wrap gap-x-8 gap-y-3">
            <DocsLink path="deployment/docker">Self-hosting guide</DocsLink>
            <TextLink href="/developers">Developer platform</TextLink>
          </div>
        ) : null}
      </Container>
    </Section>
  );
}
