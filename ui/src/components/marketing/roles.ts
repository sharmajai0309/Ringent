// Mirrors ROLE_PERMISSIONS in api/services/auth/permissions.py. If that mapping
// changes, update this table (the enterprise page presents it as the permission
// model, so it must stay true to the backend).

export const ROLES = ["Owner", "Admin", "Developer", "Supervisor", "Viewer"] as const;
export type RoleName = (typeof ROLES)[number];

export interface PermissionRow {
  label: string;
  /** Roles that hold the permission. */
  roles: readonly RoleName[];
}

const ADMINS: RoleName[] = ["Owner", "Admin"];

export const PERMISSION_ROWS: PermissionRow[] = [
  { label: "View agents, calls and campaigns", roles: [...ADMINS, "Developer", "Supervisor", "Viewer"] },
  { label: "View the team", roles: [...ADMINS, "Developer", "Supervisor", "Viewer"] },
  { label: "Edit agents", roles: [...ADMINS, "Developer"] },
  { label: "Test agents", roles: [...ADMINS, "Developer", "Supervisor"] },
  { label: "Manage tools and models", roles: [...ADMINS, "Developer"] },
  { label: "Manage API keys", roles: [...ADMINS, "Developer"] },
  { label: "Manage campaigns", roles: [...ADMINS, "Supervisor"] },
  { label: "Manage compliance settings", roles: [...ADMINS, "Supervisor"] },
  { label: "View telephony configuration", roles: [...ADMINS, "Developer", "Supervisor"] },
  { label: "Manage telephony", roles: ADMINS },
  { label: "View billing", roles: [...ADMINS, "Supervisor"] },
  { label: "Manage billing and top-ups", roles: ADMINS },
  { label: "Manage the team and settings", roles: ADMINS },
  { label: "View the audit log", roles: ADMINS },
];
