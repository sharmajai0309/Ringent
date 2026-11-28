import { Building2, Code2, Store } from "lucide-react";

import { Container, MonoLabel, Section, SectionHeader, TextLink } from "../primitives";
import { ANCHORS } from "../site-config";

export function AudiencePaths() {
  return (
    <Section tone="alt">
      <Container>
        <SectionHeader
          eyebrow="One platform, three ways in"
          title="Start where you are. Grow into the rest."
          description="The same voice-agent platform sits underneath whether you run a shop, build for clients or manage voice across an organisation."
        />

        <div className="mt-14 grid gap-5 lg:grid-cols-3 [&>*]:min-w-0">
          <article className="flex flex-col rounded-2xl border border-rs-border bg-rs-surface p-6 sm:p-7">
            <Store className="size-5 text-rs-accent" aria-hidden />
            <h3 className="mt-5 font-rs-display text-[22px] font-semibold tracking-[-0.01em] text-rs-text">
              For businesses
            </h3>
            <p className="mt-2 text-[15.5px] leading-relaxed text-rs-text-2">
              Get a phone agent running without starting from a blank canvas.
            </p>
            <ul className="mt-5 space-y-2 text-[14.5px] text-rs-text-2">
              <li>Describe your business in plain language</li>
              <li>Review the topics the agent will handle</li>
              <li>Test it in your browser, then connect your phone provider</li>
              <li>Read the transcript and outcome of every call</li>
            </ul>
            <div className="mt-auto pt-8">
              <TextLink href="/solutions/businesses">Explore business use cases</TextLink>
            </div>
          </article>

          <article className="flex flex-col rounded-2xl border border-rs-border bg-rs-surface p-6 sm:p-7">
            <Code2 className="size-5 text-rs-accent" aria-hidden />
            <h3 className="mt-5 font-rs-display text-[22px] font-semibold tracking-[-0.01em] text-rs-text">
              For developers
            </h3>
            <p className="mt-2 text-[15.5px] leading-relaxed text-rs-text-2">
              Voice infrastructure you can build on.
            </p>
            <pre
              className="mt-5 overflow-x-auto rounded-lg border border-rs-border bg-rs-bg p-3 font-mono text-[12.5px] leading-[1.7] text-rs-text-2"
              tabIndex={0}
              aria-label="Example SDK code"
            >
              <code>{`wf = Workflow(client=client, name="intake")
start = wf.add(type="startCall", ...)
wf.edge(start, qualify, label="interested")
client.save_workflow(workflow_id=123, workflow=wf)`}</code>
            </pre>
            <p className="mt-4 text-[14.5px] text-rs-text-2">
              REST API, Python and TypeScript SDKs, an MCP server, your own provider keys and self-hosting.
            </p>
            <div className="mt-auto pt-8">
              <TextLink href={`/developers#${ANCHORS.sdks}`}>Explore developer tools</TextLink>
            </div>
          </article>

          <article className="flex flex-col rounded-2xl border border-rs-border bg-rs-surface p-6 sm:p-7">
            <Building2 className="size-5 text-rs-accent" aria-hidden />
            <h3 className="mt-5 font-rs-display text-[22px] font-semibold tracking-[-0.01em] text-rs-text">
              For enterprise
            </h3>
            <p className="mt-2 text-[15.5px] leading-relaxed text-rs-text-2">
              Manage voice agents across your organisation.
            </p>
            <div className="mt-5 rounded-lg border border-rs-border bg-rs-bg p-3" role="img" aria-label="Organisation with roles and several agents">
              <MonoLabel>Organisation</MonoLabel>
              <div className="mt-2 flex flex-wrap gap-1.5 text-[12.5px] text-rs-text-2" aria-hidden>
                {["Owner", "Admin", "Developer", "Supervisor", "Viewer"].map((role) => (
                  <span key={role} className="rounded-md border border-rs-border-strong px-2 py-1">
                    {role}
                  </span>
                ))}
              </div>
              <div className="mt-3 grid grid-cols-3 gap-1.5 text-[12.5px] text-rs-text" aria-hidden>
                {["Sales line", "Support line", "Bookings"].map((agent) => (
                  <span key={agent} className="rounded-md bg-rs-elevated px-2 py-1.5 text-center">
                    {agent}
                  </span>
                ))}
              </div>
            </div>
            <p className="mt-4 text-[14.5px] text-rs-text-2">
              Multiple agents, role-based permissions, an audit log and centralised call outcomes.
            </p>
            <div className="mt-auto pt-8">
              <TextLink href="/enterprise">Explore enterprise features</TextLink>
            </div>
          </article>
        </div>
      </Container>
    </Section>
  );
}
