import { Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { ANCHORS } from "../site-config";
import { Waveform } from "../visuals/Waveform";

const POINTS = [
  {
    title: "Hindi, Hinglish and English",
    body: "Hindi-first defaults for transcription and voice, with callers free to switch language mid-sentence.",
  },
  {
    title: "Pick the voice",
    body: "Choose a voice and speaking speed from your voice provider. Preview voices before you publish.",
  },
  {
    title: "Tune the turn-taking",
    body: "Set how long the agent waits after the caller pauses, how interruptions are handled and the longest a call may run.",
  },
];

export function VoiceSection() {
  return (
    <Section id={ANCHORS.voice} tone="alt">
      <Container className="grid gap-14 lg:grid-cols-[1fr_1.1fr] lg:items-center [&>*]:min-w-0">
        <div>
          <SectionHeader
            eyebrow="Voice and language"
            title="Speak the way your customers speak."
            description="Indian callers move between Hindi and English without thinking about it. The agent is set up to follow them."
          />
          <dl className="mt-10 space-y-6">
            {POINTS.map((point) => (
              <div key={point.title}>
                <dt className="text-[16px] font-medium text-rs-text">{point.title}</dt>
                <dd className="mt-1 text-[15px] leading-relaxed text-rs-text-2">{point.body}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-8 border-t border-rs-border pt-5 text-[13.5px] leading-relaxed text-rs-muted">
            Recognition quality depends on the audio, the accent and the speech provider you choose. Test with your
            own callers before you rely on it.
          </p>
        </div>

        <figure className="rounded-2xl border border-rs-border-strong bg-rs-surface p-5 sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <MonoLabel>Hindi + English in one call</MonoLabel>
            <MonoLabel>Example</MonoLabel>
          </div>
          <div className="mt-4 h-14 rounded-lg bg-rs-bg px-3 py-2">
            <Waveform bars={48} state="listening" />
          </div>
          <ol className="mt-5 space-y-3 text-[14.5px] leading-relaxed" aria-label="Example transcript">
            <li>
              <MonoLabel>Caller</MonoLabel>
              <p className="mt-1 text-rs-text-2">I need to reschedule tomorrow&apos;s appointment. Can we do it for Friday?</p>
            </li>
            <li>
              <MonoLabel>Agent</MonoLabel>
              <p className="mt-1 rounded-lg bg-rs-elevated px-3 py-2 text-rs-text">
                Of course. Would Friday morning or evening suit you better?
              </p>
            </li>
            <li>
              <MonoLabel>Caller</MonoLabel>
              <p className="mt-1 text-rs-text-2">Evening is better, around 5 pm.</p>
            </li>
          </ol>
          <figcaption className="mt-5 border-t border-rs-border pt-3 text-[12px] text-rs-muted">
            Illustrative example. The voice samples are in the next section.
          </figcaption>
        </figure>
      </Container>
    </Section>
  );
}
