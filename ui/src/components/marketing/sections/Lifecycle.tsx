import { cn } from "@/lib/utils";

import { Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { ANCHORS } from "../site-config";

// The real order of work in the product. Setup happens once; live calling
// follows the flow you configured; review happens after each call.
const PHASES = [
  {
    name: "Set up",
    note: "Once",
    steps: [
      { title: "Describe your business", body: "Write what you sell, your prices and offers, hours and policies, in plain language." },
      { title: "Plan the agent", body: "Plan My Agent drafts a call flow: a menu and the topics callers ask about." },
      { title: "Review and edit topics", body: "Switch topics on or off, rename them and correct the facts before anything goes live." },
      { title: "Test by voice or text", body: "Talk to the agent in your browser, or chat with it as text, before any phone line is connected." },
    ],
  },
  {
    name: "Go live",
    note: "Your phone provider",
    steps: [
      { title: "Connect a number or launch a campaign", body: "Link your own phone provider account for inbound calls, or run an outbound calling campaign." },
      { title: "The agent handles the call", body: "It listens, answers from your facts, moves between topics and ends the call when the caller is done." },
    ],
  },
  {
    name: "Review",
    note: "After every call",
    steps: [
      { title: "Read what happened", body: "Recording, transcript, captured fields and call outcome are saved for your team to follow up on." },
    ],
  },
] as const;

export function Lifecycle({ id = ANCHORS.howItWorks }: { id?: string }) {
  let counter = 0;
  return (
    <Section id={id}>
      <Container>
        <SectionHeader
          eyebrow="How it works"
          title="From a description to a phone line that answers."
          description="Setup, live calling and review are separate stages. Generating a call flow does not connect a phone number for you: the phone line comes from your own provider account."
        />

        <div className="mt-14 grid gap-5 lg:grid-cols-[4fr_3fr_2.4fr] [&>*]:min-w-0">
          {PHASES.map((phase) => (
            <div key={phase.name} className="rounded-2xl border border-rs-border bg-rs-surface p-6">
              <div className="flex items-baseline justify-between gap-3 border-b border-rs-border pb-4">
                <h3 className="font-rs-display text-[18px] font-semibold text-rs-text">{phase.name}</h3>
                <MonoLabel>{phase.note}</MonoLabel>
              </div>
              <ol className="mt-5 space-y-5">
                {phase.steps.map((step) => {
                  counter += 1;
                  return (
                    <li key={step.title} className="grid grid-cols-[1.75rem_1fr] gap-x-3">
                      <span
                        className={cn(
                          "mt-0.5 flex size-7 items-center justify-center rounded-full border border-rs-border-strong font-mono text-[12px] text-rs-text-2",
                        )}
                        aria-hidden
                      >
                        {counter}
                      </span>
                      <div>
                        <p className="text-[15.5px] font-medium text-rs-text">
                          <span className="sr-only">Step {counter}: </span>
                          {step.title}
                        </p>
                        <p className="mt-1 text-[14.5px] leading-relaxed text-rs-text-2">{step.body}</p>
                      </div>
                    </li>
                  );
                })}
              </ol>
            </div>
          ))}
        </div>
      </Container>
    </Section>
  );
}
