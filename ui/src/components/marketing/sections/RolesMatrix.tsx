import { Check } from "lucide-react";

import { Container, Section, SectionHeader } from "../primitives";
import { PERMISSION_ROWS, ROLES } from "../roles";

export function RolesMatrix() {
  return (
    <Section tone="alt">
      <Container>
        <SectionHeader
          eyebrow="Roles and permissions"
          title="Give people the access their job needs, and no more."
          description="Five roles ship with the platform. Owners and admins hold every permission; admins can invite and assign Developer, Supervisor and Viewer, and only the owner manages admins."
        />
        <div
          className="relative mt-12 overflow-x-auto rounded-2xl border border-rs-border bg-rs-surface"
          tabIndex={0}
          role="region"
          aria-label="Permissions by role (scrollable)"
        >
          <table className="w-full min-w-[640px] border-collapse text-left text-[14px]">
            <caption className="sr-only">Which roles hold which permissions</caption>
            <thead>
              <tr className="border-b border-rs-border">
                <th scope="col" className="px-5 py-3.5 text-[13px] font-medium text-rs-muted">
                  Permission
                </th>
                {ROLES.map((role) => (
                  <th key={role} scope="col" className="px-3 py-3.5 text-center text-[13px] font-medium text-rs-text">
                    {role}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {PERMISSION_ROWS.map((row) => (
                <tr key={row.label} className="border-b border-rs-border last:border-b-0">
                  <th scope="row" className="px-5 py-3 text-[14px] font-normal text-rs-text-2">
                    {row.label}
                  </th>
                  {ROLES.map((role) => {
                    const allowed = row.roles.includes(role);
                    return (
                      <td key={role} className="px-3 py-3 text-center">
                        {allowed ? (
                          <>
                            <Check className="mx-auto size-4 text-rs-accent" aria-hidden />
                            <span className="sr-only">Yes</span>
                          </>
                        ) : (
                          <span className="text-rs-border-strong" aria-hidden>
                            –
                          </span>
                        )}
                        {!allowed ? <span className="sr-only">No</span> : null}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Container>
    </Section>
  );
}
