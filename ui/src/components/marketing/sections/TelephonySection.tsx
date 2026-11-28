import { DocsLink } from "../DocsLink";
import { Container, Panel, Section, SectionHeader } from "../primitives";
import { ANCHORS,SUPPORTED_TELEPHONY } from "../site-config";
import { TopicFlow } from "../visuals/TopicFlow";

const CAPABILITIES = [
  { title: "Inbound calls", body: "Point a number you own at an agent and it answers." },
  { title: "Outbound calls", body: "Place a test call from an agent, or run a campaign against a list of contacts." },
  { title: "Edit the flow, not the code", body: "Change topics, prompts and branching in the visual workflow editor." },
  { title: "Hand off to a person", body: "Add a transfer step for the calls an agent should not handle alone." },
];

export function TelephonySection() {
  return (
    <Section id={ANCHORS.telephony}>
      <Container className="grid gap-14 lg:grid-cols-[1fr_1.05fr] lg:items-start [&>*]:min-w-0">
        <div>
          <SectionHeader
            eyebrow="Telephony and workflows"
            title="Your phone provider. Your call flow."
            description="Ringent does not sell phone numbers or minutes. You connect the provider you already use, and decide what the agent does once a call connects."
          />
          <ul className="mt-10 grid gap-x-8 gap-y-6 sm:grid-cols-2 [&>*]:min-w-0">
            {CAPABILITIES.map((item) => (
              <li key={item.title}>
                <p className="text-[15.5px] font-medium text-rs-text">{item.title}</p>
                <p className="mt-1 text-[14.5px] leading-relaxed text-rs-text-2">{item.body}</p>
              </li>
            ))}
          </ul>
          <div className="mt-10 border-t border-rs-border pt-6">
            <p className="text-[13.5px] text-rs-muted">Supported phone connections</p>
            <p className="mt-2 text-[15px] leading-relaxed text-rs-text">{SUPPORTED_TELEPHONY.join(" · ")}</p>
            <div className="mt-5">
              <DocsLink path="integrations/telephony/overview">Telephony setup guides</DocsLink>
            </div>
          </div>
        </div>

        <Panel className="p-5 sm:p-7">
          <p className="font-mono text-[12px] uppercase tracking-[0.12em] text-rs-muted">Shape of a call flow</p>
          <TopicFlow
            className="mt-5"
            topics={["Pricing", "Booking", "Offers", "Support", "Callback", "Store details"]}
          />
          <p className="mt-6 border-t border-rs-border pt-4 text-[13px] leading-relaxed text-rs-muted">
            In a flow drafted by Plan My Agent, callers can move between topics and only the wrap-up step ends the
            call, so an unclear answer does not hang up on someone. Topic names are examples.
          </p>
        </Panel>
      </Container>
    </Section>
  );
}
