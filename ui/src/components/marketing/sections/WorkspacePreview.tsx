import { PhoneIncoming, PhoneOutgoing } from "lucide-react";

import { Chip, Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { TopicFlow } from "../visuals/TopicFlow";
import { Waveform } from "../visuals/Waveform";

// Illustrative rows. Numbers are masked and every value is made up.
const RECENT_CALLS = [
  { dir: "in", caller: "+91 98••• ••210", topic: "Offers and payments", length: "2:14", outcome: "Callback requested" },
  { dir: "in", caller: "+91 97••• ••845", topic: "Product availability", length: "1:02", outcome: "Enquiry answered" },
  { dir: "out", caller: "+91 99••• ••376", topic: "Follow-up", length: "0:48", outcome: "No answer" },
  { dir: "in", caller: "+91 90••• ••519", topic: "Exchange", length: "3:27", outcome: "Visit planned" },
] as const;

export function WorkspacePreview({ id }: { id?: string }) {
  return (
    <Section id={id} tone="base">
      <Container>
        <SectionHeader
          eyebrow="The workspace"
          title="Set it up once. Review every call."
          description="You configure the call flow in one place. Every call afterwards leaves a record: who called, what they wanted, what was captured and how it ended."
        />

        <figure className="mt-14 overflow-hidden rounded-2xl border border-rs-border-strong bg-rs-surface shadow-[0_30px_80px_-30px_rgba(0,0,0,0.9)]">
          <div className="grid divide-y divide-rs-border lg:grid-cols-[0.9fr_1.25fr_1.05fr] lg:divide-x lg:divide-y-0 [&>*]:min-w-0">
            <div className="p-5">
              <MonoLabel>Call flow</MonoLabel>
              <TopicFlow
                className="mt-4"
                topics={["Availability", "Offers", "Exchange", "Hours", "Callback"]}
              />
            </div>

            <div className="min-w-0 p-5">
              <MonoLabel>Recent calls</MonoLabel>
              <ul className="mt-4 divide-y divide-rs-border" aria-label="Example call list">
                {RECENT_CALLS.map((call, index) => {
                  const Icon = call.dir === "in" ? PhoneIncoming : PhoneOutgoing;
                  return (
                    <li
                      key={call.caller}
                      className="grid grid-cols-[auto_1fr_auto] items-center gap-3 py-3 text-[13.5px]"
                      aria-current={index === 0 ? "true" : undefined}
                    >
                      <Icon className="size-4 text-rs-muted" aria-hidden />
                      <div className="min-w-0">
                        <p className="truncate font-medium text-rs-text">{call.caller}</p>
                        <p className="truncate text-rs-muted">
                          {call.dir === "in" ? "Inbound" : "Outbound"} · {call.topic}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="font-mono text-[12px] tabular-nums text-rs-text-2">{call.length}</p>
                        <Chip tone={index === 0 ? "accent" : "neutral"} className="mt-1 hidden sm:inline-flex">
                          {call.outcome}
                        </Chip>
                      </div>
                    </li>
                  );
                })}
              </ul>
            </div>

            <div className="min-w-0 bg-rs-bg-2 p-5">
              <MonoLabel>Call record</MonoLabel>
              <div className="mt-4 flex items-center gap-3 rounded-lg border border-rs-border bg-rs-bg px-3 py-2">
                <span className="font-mono text-[12px] tabular-nums text-rs-text-2">0:00 / 2:14</span>
                <div className="h-8 flex-1">
                  <Waveform bars={34} state="idle" />
                </div>
              </div>
              <ol className="mt-4 space-y-3 text-[13.5px] leading-relaxed" aria-label="Example transcript excerpt">
                <li>
                  <MonoLabel>Caller</MonoLabel>
                  <p className="mt-1 text-rs-text-2">I&apos;m looking for the iPhone 16 Pro Max. Is EMI available?</p>
                </li>
                <li>
                  <MonoLabel>Agent</MonoLabel>
                  <p className="mt-1 text-rs-text">Yes, EMI is available. Which bank&apos;s card do you use?</p>
                </li>
              </ol>
              <dl className="mt-5 space-y-2 border-t border-rs-border pt-4 text-[13.5px]">
                {[
                  ["Interested in", "iPhone 16 Pro Max"],
                  ["Payment", "EMI"],
                  ["Next step", "Callback requested"],
                ].map(([label, value]) => (
                  <div key={label} className="flex items-baseline justify-between gap-3">
                    <dt className="text-rs-muted">{label}</dt>
                    <dd className="text-right text-rs-text">{value}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
          <figcaption className="border-t border-rs-border px-5 py-2.5 text-[12px] text-rs-muted">
            Illustrative example. Names, numbers and calls are made up.
          </figcaption>
        </figure>
      </Container>
    </Section>
  );
}
