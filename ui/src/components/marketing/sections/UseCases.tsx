import { Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { ANCHORS } from "../site-config";

interface UseCase {
  id: string;
  title: string;
  situation: string;
  flow: string[];
  tools?: string;
}

// Scenarios, not deployments. Each describes a call flow the product can run;
// none is a customer story or a measured result.
export const USE_CASES: UseCase[] = [
  {
    id: ANCHORS.retail,
    title: "Retail stores and showrooms",
    situation: "Callers ask whether a model is in stock, what the offers are and whether they can pay by EMI.",
    flow: [
      "Answer product and availability questions from the store's own price and stock notes",
      "Explain card offers and EMI as written, without promising anything the notes do not say",
      "Take a callback or store-visit request with the caller's name and number",
    ],
    tools: "Knowledge base, WhatsApp follow-up",
  },
  {
    id: ANCHORS.clinics,
    title: "Clinics and appointment desks",
    situation: "Most calls are about timings, doctors and booking or moving an appointment.",
    flow: [
      "Share clinic timings and doctor availability",
      "Ask for the preferred day and time, then check free slots",
      "Confirm the booking and send the details on WhatsApp",
    ],
    tools: "Calendar booking, WhatsApp follow-up, human transfer",
  },
  {
    id: ANCHORS.realEstate,
    title: "Real-estate lead qualification",
    situation: "New enquiries need a quick first call to learn what the buyer wants and when they can visit.",
    flow: [
      "Call back new enquiries on a list",
      "Ask about property type, budget and timeline, one question at a time",
      "Log the answers and book a site visit or hand the lead to an agent",
    ],
    tools: "Outbound campaigns, CRM sync",
  },
  {
    id: ANCHORS.service,
    title: "Service centres",
    situation: "Customers want to report a fault, check on a repair or book a visit.",
    flow: [
      "Collect the product, the issue and the customer's contact details",
      "Look up a repair's status from your own system through an HTTP tool",
      "Book a visit or pass the call to a technician",
    ],
    tools: "HTTP API tool, call transfer",
  },
  {
    id: ANCHORS.logistics,
    title: "Delivery and logistics desks",
    situation: "Recipients ask where an order is and when it will arrive, and some deliveries need confirming.",
    flow: [
      "Fetch order status from your system and read it back",
      "Reschedule a delivery slot the customer asks for",
      "Place outbound confirmation calls for the day's deliveries",
    ],
    tools: "HTTP API tool, outbound campaigns",
  },
];

export function UseCases({
  title = "Built around the calls your business already gets.",
  eyebrow = "Use cases",
  items = USE_CASES,
}: {
  title?: string;
  eyebrow?: string;
  items?: UseCase[];
}) {
  return (
    <Section tone="alt">
      <Container>
        <SectionHeader
          eyebrow={eyebrow}
          title={title}
          description="Illustrative scenarios of how a call flow can be set up. They are examples of what the product can do, not customer stories or results."
        />
        <ul className="mt-14 divide-y divide-rs-border border-y border-rs-border">
          {items.map((useCase) => (
            <li key={useCase.id} id={useCase.id} className="scroll-mt-24 grid gap-6 py-9 lg:grid-cols-[1fr_1.4fr] lg:gap-12 [&>*]:min-w-0">
              <div>
                <h3 className="font-rs-display text-[22px] font-semibold tracking-[-0.01em] text-rs-text">
                  {useCase.title}
                </h3>
                <p className="mt-3 text-[15px] leading-relaxed text-rs-text-2">{useCase.situation}</p>
                {useCase.tools ? (
                  <p className="mt-4">
                    <MonoLabel>Uses</MonoLabel>
                    <span className="ml-2 text-[13.5px] text-rs-text-2">{useCase.tools}</span>
                  </p>
                ) : null}
              </div>
              <ol className="space-y-3">
                {useCase.flow.map((step, index) => (
                  <li key={step} className="grid grid-cols-[1.5rem_1fr] gap-x-3 text-[15px] leading-relaxed text-rs-text">
                    <span className="pt-0.5 font-mono text-[12px] text-rs-accent" aria-hidden>
                      {index + 1}
                    </span>
                    <span>{step}</span>
                  </li>
                ))}
              </ol>
            </li>
          ))}
        </ul>
      </Container>
    </Section>
  );
}
