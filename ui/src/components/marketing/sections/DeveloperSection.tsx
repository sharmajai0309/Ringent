import { CodeBlock } from "../CodeBlock";
import { DocsLink } from "../DocsLink";
import { Container, Section, SectionHeader, TextLink } from "../primitives";
import { ANCHORS } from "../site-config";
import { DEVELOPER_SNIPPETS } from "../snippets";
import { type TabItem,Tabs } from "../Tabs";

const BULLETS = [
  { title: "REST API and API keys", body: "Create, publish and run agents from your own code with scoped API keys." },
  { title: "Python and TypeScript SDKs", body: "A typed workflow builder that validates every node against the live spec." },
  { title: "MCP server", body: "Let AI assistants such as Claude Code and Cursor read your agents and the docs." },
  { title: "Your models, your keys", body: "Choose the language model, speech-to-text and voice providers, and bring your own API keys." },
];

export function DeveloperSection({ compact = false }: { compact?: boolean }) {
  const tabs: TabItem[] = DEVELOPER_SNIPPETS.map((snippet) => ({
    id: snippet.id,
    label: snippet.label,
    content: <CodeBlock code={snippet.code} language={snippet.language} caption={snippet.caption} />,
  }));

  return (
    <Section id={compact ? undefined : ANCHORS.sdks}>
      <Container className="grid gap-12 lg:grid-cols-[0.9fr_1.2fr] lg:items-start [&>*]:min-w-0">
        <div>
          <SectionHeader
            eyebrow="Developer platform"
            title="Bring your own models. Keep your options open."
            description="Everything the editor does is available through the API. Build voice agents in code, plug in the providers you prefer and run them where you want."
          />
          <dl className="mt-10 space-y-5">
            {BULLETS.map((bullet) => (
              <div key={bullet.title}>
                <dt className="text-[15.5px] font-medium text-rs-text">{bullet.title}</dt>
                <dd className="mt-1 text-[14.5px] leading-relaxed text-rs-text-2">{bullet.body}</dd>
              </div>
            ))}
          </dl>
          <div className="mt-9 flex flex-wrap gap-x-6 gap-y-3">
            <DocsLink path="sdks/introduction">SDK documentation</DocsLink>
            {compact ? <TextLink href="/developers">Developer platform</TextLink> : null}
          </div>
        </div>

        <div>
          <Tabs
            tabs={tabs}
            label="Code examples"
            listClassName="rounded-xl border border-rs-border bg-rs-bg-2 p-1 w-fit max-w-full"
            panelClassName="mt-4 outline-none focus-visible:ring-2 focus-visible:ring-rs-accent rounded-xl"
          />
          <p className="mt-4 text-[13px] text-rs-muted">
            Create an API key in your workspace first; replace <code className="font-mono">YOUR_API_KEY</code> and
            the IDs with your own. Self-hosted? Use your own backend URL.
          </p>
        </div>
      </Container>
    </Section>
  );
}
