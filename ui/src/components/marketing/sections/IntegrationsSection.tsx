import { DocsLink } from "../DocsLink";
import { Container, Section, SectionHeader } from "../primitives";
import { ANCHORS, docsUrl } from "../site-config";

// Each entry maps to something implemented in the repository (see docs/ and
// api/services/integrations). Only list what works today.
const GROUPS = [
  {
    title: "Knowledge base",
    body: "Upload PDFs, Word documents and text files, and let the agent search them during a call. Search relevant chunks of a large document, or give the agent the whole text.",
    note: "Chunked search needs an embeddings provider key; full-document mode does not.",
    doc: "voice-agent/knowledge-base",
  },
  {
    title: "Calendar and booking",
    body: "The agent checks free slots and books an appointment while the caller is on the line, through Cal.com connected to Google or Outlook calendars.",
    doc: "integrations/calendar",
  },
  {
    title: "CRM sync",
    body: "After each call, find or create the contact by phone number and log the outcome, summary and captured fields in HubSpot, LeadSquared or Zoho CRM.",
    doc: "integrations/crm",
  },
  {
    title: "WhatsApp follow-up",
    body: "Send an approved WhatsApp Business template after the call: a confirmation, a payment link, a summary of what was agreed. Uses your own WhatsApp Business account.",
    doc: "integrations/whatsapp",
  },
  {
    title: "Human transfer",
    body: "Move a call to a person, or to another agent, when the conversation needs one.",
    doc: "voice-agent/tools/call-transfer",
  },
  {
    title: "Outcomes and extracted fields",
    body: "Define the outcomes a call can end in and the fields to capture, such as name, interest and next step, so results arrive as structured data.",
    doc: "developer/call-dispositions",
  },
];

export function IntegrationsSection() {
  return (
    <Section id={ANCHORS.integrations} tone="alt">
      <Container>
        <SectionHeader
          eyebrow="Knowledge and integrations"
          title="Connect the agent to how you already work."
          description="The agent can look things up, book, log and follow up. Each capability below is a working part of the product, set up from your agent's editor."
        />
        <div className="mt-14 grid gap-px overflow-hidden rounded-2xl border border-rs-border bg-rs-border md:grid-cols-2 lg:grid-cols-3 [&>*]:min-w-0">
          {GROUPS.map((group) => (
            <article key={group.title} className="flex flex-col bg-rs-surface p-6">
              <h3 className="font-rs-display text-[18px] font-semibold text-rs-text">{group.title}</h3>
              <p className="mt-2 text-[14.5px] leading-relaxed text-rs-text-2">{group.body}</p>
              {"note" in group && group.note ? (
                <p className="mt-2 text-[13px] text-rs-muted">{group.note}</p>
              ) : null}
              {docsUrl(group.doc) ? (
                <div className="mt-auto pt-5">
                  <DocsLink path={group.doc} className="text-[14px]">
                    Read the guide
                  </DocsLink>
                </div>
              ) : null}
            </article>
          ))}
        </div>
      </Container>
    </Section>
  );
}
