"use client";

import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import type { AccountType } from "@/lib/account-type";
import { resolveBrowserBackendUrl } from "@/lib/apiClient";

const PROVIDERS = [
  {
    id: "google",
    label: "Google",
    icon: (
      <svg viewBox="0 0 24 24" className="size-5" aria-hidden>
        <path fill="#4285F4" d="M23.5 12.27c0-.85-.08-1.67-.22-2.45H12v4.64h6.45a5.5 5.5 0 0 1-2.39 3.62v3h3.87c2.27-2.09 3.57-5.17 3.57-8.81Z" />
        <path fill="#34A853" d="M12 24c3.24 0 5.95-1.07 7.93-2.91l-3.87-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.71-4.94H1.29v3.1A12 12 0 0 0 12 24Z" />
        <path fill="#FBBC05" d="M5.29 14.3A7.2 7.2 0 0 1 4.91 12c0-.8.14-1.57.38-2.3v-3.1H1.29A12 12 0 0 0 0 12c0 1.94.46 3.77 1.29 5.4l4-3.1Z" />
        <path fill="#EA4335" d="M12 4.75c1.76 0 3.34.61 4.58 1.8l3.43-3.43C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.6l4 3.1C6.23 6.86 8.88 4.75 12 4.75Z" />
      </svg>
    ),
  },
  {
    id: "github",
    label: "GitHub",
    icon: (
      <svg viewBox="0 0 24 24" className="size-5" fill="currentColor" aria-hidden>
        <path d="M12 .5A11.5 11.5 0 0 0 .5 12c0 5.08 3.29 9.39 7.86 10.91.58.1.79-.25.79-.56v-2c-3.2.7-3.87-1.37-3.87-1.37-.52-1.33-1.28-1.69-1.28-1.69-1.04-.71.08-.7.08-.7 1.15.08 1.76 1.19 1.76 1.19 1.03 1.76 2.69 1.25 3.35.96.1-.75.4-1.25.73-1.54-2.55-.29-5.24-1.28-5.24-5.69 0-1.26.45-2.28 1.19-3.09-.12-.29-.52-1.46.11-3.05 0 0 .97-.31 3.17 1.18a11 11 0 0 1 5.76 0c2.2-1.49 3.17-1.18 3.17-1.18.63 1.59.23 2.76.11 3.05.74.81 1.19 1.83 1.19 3.09 0 4.42-2.69 5.39-5.25 5.68.41.36.78 1.06.78 2.14v3.17c0 .31.21.67.8.56A11.5 11.5 0 0 0 23.5 12 11.5 11.5 0 0 0 12 .5Z" />
      </svg>
    ),
  },
] as const;

/**
 * "Or continue with" row. A click goes to the backend, which sends the browser to the provider
 * (api/routes/oauth.py). `type` and `invite` are carried through so a new account gets the
 * account type chosen on the sign-up form.
 */
export function OAuthButtons({
  accountType,
  inviteToken,
  enabled,
}: {
  accountType?: AccountType;
  inviteToken?: string;
  /** Provider ids the server has credentials for (from /health). */
  enabled: string[];
}) {
  const start = (id: string) => {
    if (!enabled.includes(id)) {
      toast.error(`Sign-in with ${id === "google" ? "Google" : "GitHub"} is not set up on this server yet.`);
      return;
    }
    const params = new URLSearchParams();
    if (accountType) params.set("type", accountType);
    if (inviteToken) params.set("invite", inviteToken);
    const query = params.toString();
    window.location.href = `${resolveBrowserBackendUrl()}/api/v1/auth/oauth/${id}/start${query ? `?${query}` : ""}`;
  };

  return (
    <>
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        <span className="h-px flex-1 bg-border/70" />
        Or continue with
        <span className="h-px flex-1 bg-border/70" />
      </div>
      <div className="grid grid-cols-2 gap-3">
        {PROVIDERS.map((provider) => (
          <Button
            key={provider.id}
            type="button"
            variant="outline"
            className="h-11 cursor-pointer gap-2.5 bg-background/40"
            onClick={() => start(provider.id)}
          >
            {provider.icon}
            {provider.label}
          </Button>
        ))}
      </div>
    </>
  );
}
