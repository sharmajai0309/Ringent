import { Container, MonoLabel, Section, SectionHeader, TextLink } from "../primitives";
import { ROLES } from "../roles";

const POINTS = [
  { title: "Several agents, one workspace", body: "Run separate agents for sales, support and bookings side by side." },
  { title: "Role-based access", body: "Five roles with scoped permissions, from owner to read-only viewer." },
  { title: "An audit trail", body: "Owners and admins can review who changed what and when." },
  { title: "Central call outcomes", body: "Recordings, transcripts and outcomes live in one place for every agent." },
];

function Box({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`rounded-lg border border-rs-border-strong bg-rs-elevated px-3 py-2 text-center text-[13px] text-rs-text ${className}`}>
      {children}
    </div>
  );
}

/** Organisation → people and roles → agents → call records. Names are examples. */
export function OrgDiagram() {
  return (
    <div
      className="rounded-2xl border border-rs-border-strong bg-rs-surface p-5 sm:p-7"
      role="img"
      aria-label="An organisation contains team members with roles, several voice agents, and their call records"
    >
      <div aria-hidden>
        <MonoLabel>Organisation</MonoLabel>
        <Box className="mt-2 border-rs-accent/50 bg-rs-accent/10 font-medium">Your company</Box>

        <div className="mt-5 grid gap-5 sm:grid-cols-2 [&>*]:min-w-0">
          <div>
            <MonoLabel>People and roles</MonoLabel>
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {ROLES.map((role) => (
                <li key={role} className="rounded-md border border-rs-border-strong px-2 py-1 text-[12.5px] text-rs-text-2">
                  {role}
                </li>
              ))}
            </ul>
          </div>
          <div>
            <MonoLabel>Voice agents (examples)</MonoLabel>
            <ul className="mt-2 grid gap-1.5">
              {["Sales line", "Support line", "Appointment desk"].map((agent) => (
                <li key={agent}>
                  <Box>{agent}</Box>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="mt-5">
          <MonoLabel>Every call</MonoLabel>
          <div className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-4 [&>*]:min-w-0">
            {["Recording", "Transcript", "Captured fields", "Outcome"].map((item) => (
              <Box key={item} className="bg-rs-bg text-rs-text-2">
                {item}
              </Box>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

export function OrgOverview({ showLink = true }: { showLink?: boolean }) {
  return (
    <Section tone="base">
      <Container className="grid gap-14 lg:grid-cols-[1fr_1.1fr] lg:items-center [&>*]:min-w-0">
        <div>
          <SectionHeader
            eyebrow="Enterprise management"
            title="One organisation. Multiple agents. Clear ownership."
            description="Give each team the access it needs, keep every agent's calls in one place and know who changed what."
          />
          <dl className="mt-10 space-y-5">
            {POINTS.map((point) => (
              <div key={point.title}>
                <dt className="text-[15.5px] font-medium text-rs-text">{point.title}</dt>
                <dd className="mt-1 text-[14.5px] leading-relaxed text-rs-text-2">{point.body}</dd>
              </div>
            ))}
          </dl>
          {showLink ? (
            <div className="mt-9">
              <TextLink href="/enterprise">See roles and permissions</TextLink>
            </div>
          ) : null}
        </div>
        <OrgDiagram />
      </Container>
    </Section>
  );
}
