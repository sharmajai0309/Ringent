import { Container, MonoLabel } from "../primitives";
import { SUPPORTED_TELEPHONY } from "../site-config";

// Providers named in the README / provider registry. Plain text on purpose: this
// is a statement of what you can connect, not a customer or partner logo strip.
const MODEL_PROVIDERS = [
  { label: "Language models", names: ["OpenAI", "Groq", "Google Gemini", "Azure OpenAI", "OpenRouter", "Sarvam"] },
  { label: "Speech to text", names: ["Deepgram", "Sarvam", "AssemblyAI", "Speechmatics"] },
  { label: "Voices", names: ["Sarvam", "ElevenLabs", "Cartesia", "Deepgram"] },
];

export function ProviderStrip() {
  return (
    <section aria-labelledby="providers-heading" className="border-t border-rs-border bg-rs-bg-2 py-12">
      <Container>
        <h2 id="providers-heading" className="max-w-2xl text-[15px] leading-relaxed text-rs-text-2">
          <span className="font-medium text-rs-text">Bring the providers you already use.</span> Connect your own
          phone provider and your own model keys. Ringent supports these, among others.
        </h2>
        <dl className="mt-8 grid gap-x-10 gap-y-6 md:grid-cols-2 lg:grid-cols-4 [&>*]:min-w-0">
          <div>
            <dt>
              <MonoLabel>Phone providers</MonoLabel>
            </dt>
            <dd className="mt-2 text-[14px] leading-relaxed text-rs-text">{SUPPORTED_TELEPHONY.join(", ")}</dd>
          </div>
          {MODEL_PROVIDERS.map((group) => (
            <div key={group.label}>
              <dt>
                <MonoLabel>{group.label}</MonoLabel>
              </dt>
              <dd className="mt-2 text-[14px] leading-relaxed text-rs-text">{group.names.join(", ")}</dd>
            </div>
          ))}
        </dl>
      </Container>
    </section>
  );
}
