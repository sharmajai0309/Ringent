import { ButtonLink, Container, TextLink } from "../primitives";
import { RingMotif } from "../visuals/RingMotif";

export function FinalCta({
  startHref,
  title = "Give every call a better next step.",
  description = "Describe your business, review the call flow it drafts and talk to the agent in your browser. Connect a phone line when you are happy with it.",
}: {
  startHref: string;
  title?: string;
  description?: string;
}) {
  return (
    <section className="relative overflow-hidden border-t border-rs-border bg-rs-bg py-24 sm:py-32">
      <RingMotif className="absolute left-1/2 top-1/2 w-[860px] -translate-x-1/2 -translate-y-1/2 opacity-50" />
      <Container className="relative text-center">
        <h2 className="mx-auto max-w-3xl font-rs-display text-[clamp(2rem,4.6vw,3.5rem)] font-bold leading-[1.06] tracking-[-0.03em] text-rs-text text-balance">
          {title}
        </h2>
        <p className="mx-auto mt-6 max-w-xl text-[17px] leading-relaxed text-rs-text-2 text-pretty">{description}</p>
        <div className="mt-9 flex flex-col items-center justify-center gap-3 sm:flex-row">
          <ButtonLink href={startHref}>Start building</ButtonLink>
          <ButtonLink href="/product" variant="secondary">
            Explore the platform
          </ButtonLink>
        </div>
        <p className="mt-6 text-[14.5px] text-rs-muted">
          Building with code?{" "}
          <TextLink href="/developers" className="text-[14.5px] text-rs-text-2">
            Explore the developer platform
          </TextLink>
        </p>
      </Container>
    </section>
  );
}
