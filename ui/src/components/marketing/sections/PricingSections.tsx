import { Container, Section, SectionHeader, TextLink } from "../primitives";

// Billing facts, from api/services/billing (service.py, config.py) and the
// Billing page in the app: a prepaid wallet, per-second charging at a
// per-minute rate, Razorpay top-ups. The rate itself is configured per
// deployment and shown in the app's Billing page, so no number is published here.

const MODEL_POINTS = [
  {
    title: "A prepaid wallet",
    body: "Add credit before you call. Calls draw from it, and you can see the balance and every charge in the app.",
  },
  {
    title: "Charged per second",
    body: "Call time is charged by the second at a per-minute rate, so a short call costs less than a full minute.",
  },
  {
    title: "Top up with Razorpay",
    body: "Add credit through Razorpay checkout from the Billing page.",
  },
];

export function PricingSummary() {
  return (
    <Section tone="alt">
      <Container className="grid gap-12 lg:grid-cols-[1fr_1.4fr] lg:items-start [&>*]:min-w-0">
        <SectionHeader
          eyebrow="Pricing"
          title="Pay for call time, not for seats."
          description="Ringent bills from a prepaid wallet, per second of call time. You see the rate on the Billing page before you add credit."
        />
        <div>
          <dl className="space-y-5">
            {MODEL_POINTS.map((point) => (
              <div key={point.title} className="grid gap-1 border-b border-rs-border pb-5 last:border-b-0 last:pb-0 sm:grid-cols-[12rem_1fr] sm:gap-6 [&>*]:min-w-0">
                <dt className="text-[15.5px] font-medium text-rs-text">{point.title}</dt>
                <dd className="text-[14.5px] leading-relaxed text-rs-text-2">{point.body}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-6 text-[14px] leading-relaxed text-rs-muted">
            Your phone provider and any model providers whose keys you bring charge you separately.
          </p>
          <div className="mt-6">
            <TextLink href="/pricing">How billing works</TextLink>
          </div>
        </div>
      </Container>
    </Section>
  );
}

const WHO_BILLS_WHAT = [
  {
    item: "Call time on Ringent",
    who: "Ringent",
    how: "From your prepaid wallet, per second, at the per-minute rate shown in the app's Billing page.",
  },
  {
    item: "Phone numbers and phone minutes",
    who: "Your phone provider",
    how: "Ringent does not sell numbers or minutes. Twilio, Plivo, Exotel and the other supported providers bill you directly.",
  },
  {
    item: "Language model, speech-to-text and voice",
    who: "Your providers, or Ringent-managed models",
    how: "With your own API keys, each provider bills you. Where a deployment offers Ringent-managed models, their cost is included in the call rate shown in the app.",
  },
  {
    item: "Self-hosted deployments",
    who: "You",
    how: "You run the infrastructure and pay your providers; the billing page is optional for your own installation.",
  },
];

export function BillingExplained() {
  return (
    <Section tone="base">
      <Container>
        <SectionHeader
          eyebrow="How billing works"
          title="Who bills you for what."
          description="Voice calls involve more than one provider. This is how the costs split."
        />
        <div
          className="relative mt-12 overflow-x-auto rounded-2xl border border-rs-border bg-rs-surface"
          tabIndex={0}
          role="region"
          aria-label="Who bills what (scrollable)"
        >
          <table className="w-full min-w-[680px] border-collapse text-left text-[14.5px]">
            <caption className="sr-only">Which party bills which cost</caption>
            <thead>
              <tr className="border-b border-rs-border text-[13px] text-rs-muted">
                <th scope="col" className="px-5 py-3.5 font-medium">Cost</th>
                <th scope="col" className="px-5 py-3.5 font-medium">Billed by</th>
                <th scope="col" className="px-5 py-3.5 font-medium">How</th>
              </tr>
            </thead>
            <tbody>
              {WHO_BILLS_WHAT.map((row) => (
                <tr key={row.item} className="border-b border-rs-border align-top last:border-b-0">
                  <th scope="row" className="px-5 py-4 font-medium text-rs-text">{row.item}</th>
                  <td className="px-5 py-4 text-rs-text">{row.who}</td>
                  <td className="px-5 py-4 leading-relaxed text-rs-text-2">{row.how}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Container>
    </Section>
  );
}
