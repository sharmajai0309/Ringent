import { PlanDemo } from "../PlanDemo";
import { Container, Section, SectionHeader } from "../primitives";
import { ANCHORS } from "../site-config";

export function PlanMyAgentSection() {
  return (
    <Section id={ANCHORS.planMyAgent} tone="alt">
      <Container>
        <SectionHeader
          eyebrow="Plan My Agent"
          title="Start with what you know about your business."
          description="Describe your products and services, pricing and offers, opening hours, FAQs, booking policies and support information. Ringent drafts the call flow; you review and edit it."
        />
        <div className="mt-14">
          <PlanDemo />
        </div>
        <ul className="mt-8 grid gap-x-8 gap-y-3 text-[14.5px] leading-relaxed text-rs-text-2 md:grid-cols-3 [&>*]:min-w-0">
          <li>
            <span className="font-medium text-rs-text">Facts come from you.</span> Each topic copies the relevant part
            of your own text; the planner does not invent business facts.
          </li>
          <li>
            <span className="font-medium text-rs-text">You stay in control.</span> A review screen lets you switch
            topics off, rename them, edit the facts and add your own.
          </li>
          <li>
            <span className="font-medium text-rs-text">Not sure it&apos;s right? Test it.</span> Try the draft by voice
            or text in your browser before it takes a single call.
          </li>
        </ul>
      </Container>
    </Section>
  );
}
