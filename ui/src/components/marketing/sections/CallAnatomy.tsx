import { Container, MonoLabel, Section, SectionHeader } from "../primitives";
import { type TabItem,Tabs } from "../Tabs";
import { Waveform, type WaveState } from "../visuals/Waveform";

interface Stage {
  id: string;
  label: string;
  wave: WaveState;
  status: string;
  title: string;
  body: string;
  detail: string;
  example: { who: string; text: string };
}

// What happens inside a turn of a live call, in the order the pipeline runs.
// Providers are named only as examples; the choice is the customer's.
const STAGES: Stage[] = [
  {
    id: "listening",
    label: "Listening",
    wave: "listening",
    status: "Caller is speaking",
    title: "The caller's voice comes in as a stream.",
    body: "Audio arrives over the phone line or the browser. Voice-activity detection notices when the caller stops, and speech-to-text turns the audio into text as they talk.",
    detail: "Speech-to-text runs on the provider you choose, for example Deepgram or Sarvam.",
    example: { who: "Caller", text: "I'm looking for the iPhone 16 Pro Max. Is EMI available?" },
  },
  {
    id: "understanding",
    label: "Understanding",
    wave: "idle",
    status: "Agent is working out the reply",
    title: "The agent reads the transcript against your call flow.",
    body: "A language model sees what was said, the agent's instructions and the facts for the current topic. It decides what to answer and whether the caller has moved to a different topic.",
    detail: "The language model is yours to choose, and so are your API keys.",
    example: { who: "Agent (internal)", text: "Topic: Offers and payments. Ask which card the caller uses." },
  },
  {
    id: "responding",
    label: "Responding",
    wave: "speaking",
    status: "Agent is speaking",
    title: "The reply is spoken back, sentence by sentence.",
    body: "The reply is converted to speech with the voice you picked and streamed to the caller, starting with the first complete sentence rather than waiting for the whole answer.",
    detail: "Voices come from providers such as Sarvam, ElevenLabs or Cartesia.",
    example: { who: "Agent", text: "Yes, EMI is available. Which bank's card do you use?" },
  },
  {
    id: "wrapup",
    label: "Wrapping up",
    wave: "idle",
    status: "Call ended",
    title: "The call ends and the record is saved.",
    body: "When the caller is done, the agent says goodbye and the call closes. The recording, transcript, captured fields and the outcome you defined are stored for review and follow-up.",
    detail: "Follow-ups can go to your CRM or to the customer on WhatsApp.",
    example: { who: "Outcome", text: "Callback requested · Interested in: iPhone 16 Pro Max · Payment: EMI" },
  },
];

function StagePanel({ stage }: { stage: Stage }) {
  return (
    <div className="grid gap-8 rounded-2xl border border-rs-border bg-rs-surface p-6 sm:p-8 lg:grid-cols-[1.1fr_1fr] lg:items-center [&>*]:min-w-0">
      <div>
        <h3 className="font-rs-display text-[24px] font-semibold leading-snug tracking-[-0.015em] text-rs-text text-balance">
          {stage.title}
        </h3>
        <p className="mt-4 text-[16px] leading-relaxed text-rs-text-2">{stage.body}</p>
        <p className="mt-4 text-[14px] leading-relaxed text-rs-muted">{stage.detail}</p>
      </div>
      <div className="rounded-xl border border-rs-border bg-rs-bg p-5">
        <div className="flex items-center justify-between gap-3">
          <p className="text-[13px] font-medium text-rs-text">{stage.status}</p>
          <MonoLabel>Example</MonoLabel>
        </div>
        <div className="mt-4 h-14">
          <Waveform bars={36} state={stage.wave} />
        </div>
        <div className="mt-4 border-t border-rs-border pt-4">
          <MonoLabel>{stage.example.who}</MonoLabel>
          <p className="mt-1.5 text-[14.5px] leading-relaxed text-rs-text">{stage.example.text}</p>
        </div>
      </div>
    </div>
  );
}

export function CallAnatomy({ id }: { id?: string }) {
  const tabs: TabItem[] = STAGES.map((stage) => ({
    id: stage.id,
    label: stage.label,
    content: <StagePanel stage={stage} />,
  }));

  return (
    <Section id={id}>
      <Container>
        <SectionHeader
          eyebrow="Inside a call"
          title="What happens between the caller speaking and the agent answering."
          description="Every turn of a conversation follows the same path. Step through it to see where each part of the platform comes in."
        />
        <Tabs
          tabs={tabs}
          label="Stages of a call"
          className="mt-12"
          listClassName="rounded-xl border border-rs-border bg-rs-bg-2 p-1 w-fit max-w-full"
          panelClassName="mt-5 outline-none focus-visible:ring-2 focus-visible:ring-rs-accent rounded-2xl"
        />
        <p className="mt-6 text-[13px] text-rs-muted">
          Illustrative example. The transcript lines are made up and no audio plays on this page.
        </p>
      </Container>
    </Section>
  );
}
