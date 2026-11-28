"use client";

import { ExternalLink } from "lucide-react";

import { AccountTypeSection } from "@/components/AccountTypeSection";
import { AuditLogSection } from "@/components/AuditLogSection";
import { CallEventsSection } from "@/components/CallEventsSection";
import { CompanyProfileSection } from "@/components/CompanyProfileSection";
import { ComplianceSection } from "@/components/ComplianceSection";
import { DeletedAgentsSection } from "@/components/DeletedAgentsSection";
import { MCPSection } from "@/components/MCPSection";
import { OrganizationPreferencesSection } from "@/components/OrganizationPreferencesSection";
import { SecuritySection } from "@/components/SecuritySection";
import { TeamSection } from "@/components/TeamSection";
import { TelemetrySection } from "@/components/TelemetrySection";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { usePermissions } from "@/context/PermissionsContext";
import { useAuth } from "@/lib/auth";

export default function SettingsPage() {
  const { provider } = useAuth();
  const { can, loading } = usePermissions();
  const canSettings = !loading && can("settings.manage");
  return (
    <div className="container mx-auto p-6">
      <div className="w-full space-y-6">
        <div>
          <h1 className="text-3xl font-bold mb-2">Platform Settings</h1>
          <p className="text-muted-foreground">
            Manage your platform configuration and integrations.
          </p>
        </div>

        {provider === "local" && (
          <Card>
            <CardHeader>
              <CardTitle>Team</CardTitle>
              <CardDescription>
                Invite teammates to work in this workspace with you.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <TeamSection />
            </CardContent>
          </Card>
        )}

        {provider === "local" && (
          <Card>
            <CardHeader>
              <CardTitle>Security</CardTitle>
              <CardDescription>
                Two-factor authentication and your signed-in sessions.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <SecuritySection />
            </CardContent>
          </Card>
        )}

        {provider === "local" && can("audit.view") && (
          <Card>
            <CardHeader>
              <CardTitle>Audit log</CardTitle>
              <CardDescription>
                Who signed in and what changed: roles, invites, API keys, settings.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <AuditLogSection />
            </CardContent>
          </Card>
        )}

        {can("agents.view") && (
          <Card>
            <CardHeader>
              <CardTitle>Deleted agents</CardTitle>
              <CardDescription>
                Agents you deleted. Restore one before its removal date; after that it is
                removed for good, together with its call history.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <DeletedAgentsSection />
            </CardContent>
          </Card>
        )}

        {canSettings && (
          <>
        <Card>
          <CardHeader>
            <CardTitle>Company profile</CardTitle>
            <CardDescription>
              Your details and your business. We use these to set things up for you.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <CompanyProfileSection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Account type</CardTitle>
            <CardDescription>
              Tell us what this workspace is for, so the app starts and looks right for you.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <AccountTypeSection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Preferences</CardTitle>
            <CardDescription>
              Set organization-wide defaults such as the test phone number and
              timezone.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <OrganizationPreferencesSection />
          </CardContent>
        </Card>

          </>
        )}

        <Card>
          <CardHeader>
            <CardTitle>Calling compliance</CardTitle>
            <CardDescription>
              Calling hours and the numbers your campaigns must never dial.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ComplianceSection />
          </CardContent>
        </Card>

        {canSettings ? (
          <>
        <Card>
          <CardHeader>
            <CardTitle>MCP Server</CardTitle>
            <CardDescription>
              Let AI agents access your Ringent workspace and documentation via
              the Model Context Protocol.{" "}
              <a
                href="https://docs.ringent.in/integrations/mcp"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-0.5 underline"
              >
                Learn more <ExternalLink className="h-3 w-3" />
              </a>
            </CardDescription>
          </CardHeader>
          <CardContent>
            <MCPSection />
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Telemetry</CardTitle>
            <CardDescription>
              Configure Langfuse tracing for your voice agent calls.{" "}
              <a
                href="https://docs.ringent.in/configurations/tracing"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-0.5 underline"
              >
                Learn more <ExternalLink className="h-3 w-3" />
              </a>
            </CardDescription>
          </CardHeader>
          <CardContent>
            <TelemetrySection />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Call events</CardTitle>
            <CardDescription>Configure where your organization sends call diagnostics.</CardDescription>
          </CardHeader>
          <CardContent>
            <CallEventsSection />
          </CardContent>
        </Card>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            Workspace settings (preferences, MCP, telemetry, call events) are managed by the team owner and admins.
          </p>
        )}
      </div>
    </div>
  );
}
