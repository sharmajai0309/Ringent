import { ArrowRight } from "lucide-react";

import { DocsLink } from "../DocsLink";
import { Container, MonoLabel, Panel, Section, SectionHeader } from "../primitives";
import { ANCHORS, docsUrl } from "../site-config";

// ---------------------------------------------------------------------------
// /solutions/businesses
// ---------------------------------------------------------------------------

const BUSINESS_PROBLEMS = [
  { title: "Calls you miss", body: "Customers ring when the shop is busy or closed, and many do not call back." },
  { title: "The same questions, daily", body: "Price, stock, timings, offers: answers you give a hundred times, from facts you already have." },
  { title: "Details that go missing", body: "A name and a number scribbled on paper, or not taken at all." },
  { title: "No view of what was said", body: "You cannot listen to every call, so you do not know what customers actually ask." },
];

export function BusinessProblems() {
  return (
    <Section tone="alt">
      <Container>
        <SectionHeader
          eyebrow="The everyday problem"
          title="Most phone calls to a small business are the same few questions."
          description="A voice agent can take the routine ones and pass on what needs a person, so your team spends its time on the calls that matter."
        />
        <dl className="mt-12 grid gap-x-10 gap-y-8 sm:grid-cols-2 [&>*]:min-w-0">
          {BUSINESS_PROBLEMS.map((problem) => (
            <div key={problem.title} className="border-t border-rs-border pt-5">
              <dt className="text-[17px] font-medium text-rs-text">{problem.title}</dt>
              <dd className="mt-2 text-[15px] leading-relaxed text-rs-text-2">{problem.body}</dd>
            </div>
          ))}
        </dl>
      </Container>
    </Section>
  );
}

export function BeforeYouStart() {
  return (
    <Section tone="alt">
      <Container className="grid gap-10 lg:grid-cols-[1fr_1.4fr] [&>*]:min-w-0">
        <SectionHeader
          eyebrow="Before you start"
          title="What you need to get a real phone line working."
        />
        <ul className="space-y-5">
          {[
            ["Your business details", "Products, prices, offers, hours and policies, written in your own words. Rough notes are fine; you can edit what the agent plans."],
            ["A Ringent account", "Needed to build and test an agent. You can try it in your browser without a phone line."],
            ["A phone provider account", "To take or make real calls, connect an account with a provider such as Twilio, Plivo, Exotel or Telnyx. Ringent does not sell numbers or minutes."],
            ["Credit in your wallet", "Calls draw from a prepaid wallet. Check the rate on the Billing page before you top up."],
          ].map(([title, body]) => (
            <li key={title} className="grid gap-1 border-b border-rs-border pb-5 last:border-b-0 last:pb-0 sm:grid-cols-[13rem_1fr] sm:gap-6 [&>*]:min-w-0">
              <p className="text-[15.5px] font-medium text-rs-text">{title}</p>
              <p className="text-[14.5px] leading-relaxed text-rs-text-2">{body}</p>
            </li>
          ))}
        </ul>
      </Container>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// /developers
// ---------------------------------------------------------------------------

const PIPELINE = [
  { stage: "Caller audio", control: "Phone line or browser", examples: "Twilio, Plivo, Exotel, Telnyx, Vonage" },
  { stage: "Speech to text", control: "Provider, model, language, keywords", examples: "Deepgram, Sarvam, AssemblyAI" },
  { stage: "Workflow and language model", control: "Nodes, edges, prompts, tools, model", examples: "OpenAI, Groq, Gemini, Azure, OpenRouter" },
  { stage: "Text to speech", control: "Provider, voice, speed", examples: "Sarvam, ElevenLabs, Cartesia" },
  { stage: "Caller hears the reply", control: "Turn-taking, interruptions, call length", examples: "Set per workflow" },
];

export function PipelineControl() {
  return (
    <Section tone="alt">
      <Container>
        <SectionHeader
          eyebrow="The voice pipeline"
          title="You control every stage between the caller and the reply."
          description="A call is a pipeline: audio in, text, a decision, speech out. Each stage is a setting you can change, per agent."
        />
        <ol className="mt-12 grid gap-px overflow-hidden rounded-2xl border border-rs-border bg-rs-border lg:grid-cols-5 [&>*]:min-w-0">
          {PIPELINE.map((item, index) => (
            <li key={item.stage} className="relative bg-rs-surface p-5">
              <MonoLabel>Stage {index + 1}</MonoLabel>
              <p className="mt-2 font-rs-display text-[17px] font-semibold text-rs-text">{item.stage}</p>
              <p className="mt-3 text-[13.5px] leading-relaxed text-rs-text-2">{item.control}</p>
              <p className="mt-3 border-t border-rs-border pt-3 text-[12.5px] leading-relaxed text-rs-muted">
                {item.examples}
              </p>
              {index < PIPELINE.length - 1 ? (
                <ArrowRight
                  className="absolute -right-2 top-1/2 z-10 hidden size-4 -translate-y-1/2 rounded-full bg-rs-bg text-rs-muted lg:block"
                  aria-hidden
                />
              ) : null}
            </li>
          ))}
        </ol>
        <p className="mt-5 text-[13.5px] text-rs-muted">
          Examples are providers Ringent supports. Availability of a provider for a given feature is listed in the
          app&apos;s model and telephony settings.
        </p>
      </Container>
    </Section>
  );
}

export function McpSection() {
  return (
    <Section id={ANCHORS.mcp}>
      <Container className="grid gap-10 lg:grid-cols-[1fr_1.2fr] lg:items-start [&>*]:min-w-0">
        <SectionHeader
          eyebrow="MCP server"
          title="Let your AI assistant work with your workspace."
          description="Ringent exposes a Model Context Protocol server. Once connected, assistants such as Claude Code, Codex and Cursor can list your agents, fetch their definitions and search the documentation."
        />
        <Panel className="p-6">
          <ul className="space-y-3 text-[14.5px] leading-relaxed text-rs-text-2">
            <li>Authenticated with a Ringent API key sent in the <code className="font-mono text-rs-text">X-API-Key</code> header.</li>
            <li>Hosted endpoint at <code className="font-mono text-rs-text">/api/v1/mcp/</code>; on a self-hosted install, your own backend URL.</li>
            <li>The exact connection command is in the MCP tab of the code examples above.</li>
          </ul>
          <div className="mt-6">
            <DocsLink path="integrations/mcp">MCP setup guide</DocsLink>
          </div>
        </Panel>
      </Container>
    </Section>
  );
}

export function SelfHostingSection() {
  return (
    <Section id={ANCHORS.selfHosting} tone="alt">
      <Container className="grid gap-10 lg:grid-cols-[1fr_1.2fr] lg:items-start [&>*]:min-w-0">
        <SectionHeader
          eyebrow="Self-hosting"
          title="Run it on your own infrastructure."
          description="Ringent is released under the BSD 2-Clause licence. A Docker-based setup brings up the app, the API and the supporting services, so you can keep the platform, its data and its keys in your own environment."
        />
        <Panel className="p-6">
          <MonoLabel>What you run</MonoLabel>
          <ul className="mt-3 space-y-2.5 text-[14.5px] leading-relaxed text-rs-text-2">
            <li>The web app and API, plus a background worker for calls and campaigns</li>
            <li>PostgreSQL for data, Redis for queues and caching</li>
            <li>S3-compatible object storage (MinIO or AWS S3) for recordings and transcripts</li>
            <li>Your own phone-provider and model-provider accounts</li>
          </ul>
          <p className="mt-5 border-t border-rs-border pt-4 text-[13.5px] leading-relaxed text-rs-muted">
            You operate it: updates, backups, scaling and security of your deployment are yours to manage. The guides
            cover local and remote-server setups, custom domains and a production checklist.
          </p>
          <div className="mt-5 flex flex-wrap gap-x-8 gap-y-3">
            <DocsLink path="deployment/docker">Docker deployment guide</DocsLink>
            <DocsLink path="deployment/production-checklist">Production checklist</DocsLink>
          </div>
        </Panel>
      </Container>
    </Section>
  );
}

// ---------------------------------------------------------------------------
// /enterprise
// ---------------------------------------------------------------------------

const GOVERNANCE = [
  {
    title: "Audit log",
    body: "Owners and admins can review a record of changes across the workspace.",
  },
  {
    title: "Call outcomes you define",
    body: "Set the business outcomes a call can end in, and capture structured fields from each call, so results are consistent across agents.",
    doc: "developer/call-dispositions",
  },
  {
    title: "Post-call quality review",
    body: "Add a QA step to review each transcript after the call: a quality score, sentiment, a summary and tags for issues such as dead air or a frustrated caller.",
    doc: "voice-agent/qa",
  },
  {
    title: "Webhooks into your systems",
    body: "Send call results to your own endpoints, or sync them to your CRM after every call.",
    doc: "developer/webhooks",
  },
  {
    title: "Scoped API keys",
    body: "Give integrations and developers their own keys, managed by the roles that are allowed to.",
  },
  {
    title: "Deployment on your terms",
    body: "Use the hosted service, or self-host the platform with your own storage and provider accounts.",
    doc: "deployment/docker",
  },
];

export function GovernanceSection() {
  return (
    <Section>
      <Container>
        <SectionHeader
          eyebrow="Governance and operations"
          title="Operate voice at the scale of an organisation."
          description="Controls for teams that run more than one agent and need to know who changed what, how calls ended and where the data goes."
        />
        <div className="mt-14 grid gap-px overflow-hidden rounded-2xl border border-rs-border bg-rs-border md:grid-cols-2 lg:grid-cols-3 [&>*]:min-w-0">
          {GOVERNANCE.map((item) => (
            <article key={item.title} className="flex flex-col bg-rs-surface p-6">
              <h3 className="font-rs-display text-[17px] font-semibold text-rs-text">{item.title}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-rs-text-2">{item.body}</p>
              {"doc" in item && item.doc && docsUrl(item.doc) ? (
                <div className="mt-auto pt-5">
                  <DocsLink path={item.doc} className="text-[14px]">
                    Read the guide
                  </DocsLink>
                </div>
              ) : null}
            </article>
          ))}
        </div>
      </Container>
    </Section>
  );
}
