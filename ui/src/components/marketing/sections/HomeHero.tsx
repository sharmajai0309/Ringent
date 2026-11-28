import { ButtonLink, Chip, Container, TextLink } from "../primitives";
import { ANCHORS } from "../site-config";
import { CallConsole } from "../visuals/CallConsole";
import { RingMotif } from "../visuals/RingMotif";
import { PHONE_STORE } from "../visuals/scenarios";

const PROOF_STEPS = [
  "Describe your business",
  "Test it in your browser",
  "Connect your phone provider",
];

export function HomeHero({ startHref }: { startHref: string }) {
  return (
    <section className="relative overflow-hidden bg-rs-bg">
      <RingMotif className="absolute -right-48 -top-40 hidden w-[780px] opacity-60 lg:block" />
      <Container className="relative grid gap-14 pb-20 pt-14 sm:pt-20 lg:grid-cols-[1fr_1.1fr] lg:items-center lg:gap-12 lg:pb-28 lg:pt-24 [&>*]:min-w-0">
        <div>
          <Chip tone="accent">Voice agents for phone calls</Chip>
          <h1 className="mt-6 font-rs-display text-[clamp(2.75rem,6.4vw,4.75rem)] font-bold leading-[1.02] tracking-[-0.035em] text-rs-text text-balance">
            Your business, answered.
          </h1>
          <p className="mt-6 max-w-xl text-[18px] leading-relaxed text-rs-text-2 text-pretty">
            Build voice agents that answer and make business calls in Hindi, Hinglish, or English.
            Describe your business, review the call flow, and connect your agent when you&apos;re ready.
          </p>
          <div className="mt-9 flex flex-col gap-3 sm:flex-row">
            <ButtonLink href={startHref}>Start building</ButtonLink>
            <ButtonLink href={`#${ANCHORS.howItWorks}`} variant="secondary">
              See how it works
            </ButtonLink>
          </div>
          <p className="mt-5 text-[14.5px] text-rs-muted">
            Building with code?{" "}
            <TextLink href="/developers" className="text-[14.5px] text-rs-text-2">
              Explore the developer platform
            </TextLink>
          </p>

          <ol className="mt-12 grid max-w-xl gap-3 border-t border-rs-border pt-6 sm:grid-cols-3 [&>*]:min-w-0">
            {PROOF_STEPS.map((step, index) => (
              <li key={step} className="flex items-start gap-2.5 text-[13.5px] leading-snug text-rs-text-2">
                <span className="mt-px font-mono text-[12px] text-rs-accent">{index + 1}</span>
                {step}
              </li>
            ))}
          </ol>
        </div>

        <CallConsole scenario={PHONE_STORE} state="speaking" showLanguageToggle />
      </Container>
    </section>
  );
}
