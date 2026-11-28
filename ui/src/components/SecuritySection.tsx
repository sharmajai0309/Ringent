"use client";

import { Copy, LogOut, ShieldCheck } from "lucide-react";
import { QRCodeSVG } from "qrcode.react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  disableMfaApiV1AuthMfaDisablePost,
  enableMfaApiV1AuthMfaEnablePost,
  mfaStatusApiV1AuthMfaGet,
  regenerateRecoveryCodesApiV1AuthMfaRecoveryCodesPost,
  signOutEverywhereApiV1AuthSessionsRevokePost,
  startMfaSetupApiV1AuthMfaSetupPost,
} from "@/client/sdk.gen";
import type { MfaSetupResponse, MfaStatusResponse } from "@/client/types.gen";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { detailFromError } from "@/lib/apiError";
import { useAuth } from "@/lib/auth";
import { copyTextToClipboard } from "@/lib/clipboard";

function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  return (
    <div className="space-y-3 rounded-md border border-amber-500/40 bg-amber-500/5 p-4">
      <p className="text-sm font-medium">Save these recovery codes now</p>
      <p className="text-sm text-muted-foreground">
        Each works once if you lose your phone. They won&apos;t be shown again.
      </p>
      <div className="grid grid-cols-2 gap-2 font-mono text-sm" data-testid="recovery-codes">
        {codes.map((code) => (
          <span key={code}>{code}</span>
        ))}
      </div>
      <div className="flex gap-2">
        <Button
          size="sm"
          variant="outline"
          onClick={async () => {
            await copyTextToClipboard(codes.join("\n"));
            toast.success("Recovery codes copied");
          }}
        >
          <Copy className="h-4 w-4" /> Copy
        </Button>
        <Button size="sm" onClick={onDone}>
          I&apos;ve saved them
        </Button>
      </div>
    </div>
  );
}

export function SecuritySection() {
  const { user, loading: authLoading, logout } = useAuth();
  const [status, setStatus] = useState<MfaStatusResponse | null>(null);
  const [setup, setSetup] = useState<MfaSetupResponse | null>(null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [disabling, setDisabling] = useState(false);
  const [password, setPassword] = useState("");
  const [confirmSignOut, setConfirmSignOut] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const hasFetched = useRef(false);

  const load = useCallback(async () => {
    const res = await mfaStatusApiV1AuthMfaGet();
    if (res.data) setStatus(res.data);
  }, []);

  useEffect(() => {
    if (authLoading || !user || hasFetched.current) return;
    hasFetched.current = true;
    void load();
  }, [authLoading, user, load]);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } finally {
      setBusy(false);
    }
  };

  const startSetup = () =>
    run(async () => {
      const res = await startMfaSetupApiV1AuthMfaSetupPost();
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "Couldn't start two-factor setup"));
        return;
      }
      setSetup(res.data);
      setCode("");
    });

  const enable = (e: React.FormEvent) => {
    e.preventDefault();
    return run(async () => {
      const res = await enableMfaApiV1AuthMfaEnablePost({ body: { code } });
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "That code isn't right"));
        return;
      }
      setSetup(null);
      setCode("");
      setRecoveryCodes(res.data.recovery_codes);
      toast.success("Two-factor is on");
      await load();
    });
  };

  const disable = (e: React.FormEvent) => {
    e.preventDefault();
    return run(async () => {
      const res = await disableMfaApiV1AuthMfaDisablePost({ body: { password, code } });
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't turn off two-factor"));
        return;
      }
      setDisabling(false);
      setPassword("");
      setCode("");
      toast.success("Two-factor is off");
      await load();
    });
  };

  const newRecoveryCodes = (e: React.FormEvent) => {
    e.preventDefault();
    return run(async () => {
      const res = await regenerateRecoveryCodesApiV1AuthMfaRecoveryCodesPost({
        body: { code },
      });
      if (res.error || !res.data) {
        toast.error(detailFromError(res.error, "That code isn't right"));
        return;
      }
      setRecoveryCodes(res.data.recovery_codes);
      setRegenerating(false);
      setCode("");
      await load();
    });
  };

  const signOutEverywhere = () =>
    run(async () => {
      const res = await signOutEverywhereApiV1AuthSessionsRevokePost();
      if (res.error) {
        toast.error(detailFromError(res.error, "Couldn't sign out other devices"));
        return;
      }
      toast.success("Signed out on every device");
      await logout();
    });

  if (!status) {
    return <p className="text-sm text-muted-foreground">Loading security settings...</p>;
  }

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div>
            <Label>Two-factor authentication</Label>
            <p className="text-sm text-muted-foreground">
              A code from an authenticator app (Google Authenticator, Authy, 1Password) at every sign-in.
            </p>
          </div>
          {status.enabled ? (
            <Badge className="gap-1">
              <ShieldCheck className="h-3.5 w-3.5" /> On
            </Badge>
          ) : (
            <Badge variant="outline">Off</Badge>
          )}
        </div>

        {recoveryCodes && (
          <RecoveryCodes codes={recoveryCodes} onDone={() => setRecoveryCodes(null)} />
        )}

        {!status.enabled && !setup && (
          <Button size="sm" onClick={startSetup} disabled={busy}>
            Turn on two-factor
          </Button>
        )}

        {setup && (
          <form onSubmit={enable} className="space-y-3 rounded-md border p-4">
            <p className="text-sm">1. Scan this with your authenticator app:</p>
            <div className="w-fit rounded bg-white p-3">
              <QRCodeSVG value={setup.otpauth_uri} size={168} />
            </div>
            <p className="text-sm text-muted-foreground">
              Can&apos;t scan? Enter this key:{" "}
              <code className="break-all font-mono" data-testid="mfa-secret">
                {setup.secret}
              </code>
            </p>
            <div className="space-y-1">
              <Label htmlFor="mfa-enable-code">2. Enter the 6-digit code it shows</Label>
              <Input
                id="mfa-enable-code"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                inputMode="numeric"
                autoComplete="one-time-code"
                placeholder="123456"
                className="max-w-40"
              />
            </div>
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={busy || code.trim().length < 6}>
                Verify and turn on
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setSetup(null)}>
                Cancel
              </Button>
            </div>
          </form>
        )}

        {regenerating && (
          <form onSubmit={newRecoveryCodes} className="flex flex-wrap items-center gap-2 rounded-md border p-4">
            <Input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Code from your app"
              aria-label="Authenticator code"
              autoComplete="one-time-code"
              className="max-w-48"
            />
            <Button type="submit" size="sm" disabled={busy || code.trim().length < 6}>
              Create new codes
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setRegenerating(false)}>
              Cancel
            </Button>
          </form>
        )}

        {status.enabled && !disabling && !regenerating && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm text-muted-foreground">
              {status.recovery_codes_left} recovery codes left.
            </span>
            <Button size="sm" variant="outline" onClick={() => { setCode(""); setRegenerating(true); }} disabled={busy}>
              New recovery codes
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setDisabling(true)} disabled={busy}>
              Turn off
            </Button>
          </div>
        )}

        {disabling && (
          <form onSubmit={disable} className="space-y-3 rounded-md border p-4">
            <p className="text-sm">Confirm with your password and a current code (or a recovery code).</p>
            <Input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
              aria-label="Password"
              autoComplete="current-password"
            />
            <Input
              value={code}
              onChange={(e) => setCode(e.target.value)}
              placeholder="Code"
              aria-label="Two-factor code"
              autoComplete="one-time-code"
            />
            <div className="flex gap-2">
              <Button type="submit" size="sm" variant="destructive" disabled={busy || !password || !code}>
                Turn off two-factor
              </Button>
              <Button type="button" size="sm" variant="ghost" onClick={() => setDisabling(false)}>
                Cancel
              </Button>
            </div>
          </form>
        )}
      </div>

      <div className="flex items-center justify-between gap-3">
        <div>
          <Label>Sessions</Label>
          <p className="text-sm text-muted-foreground">
            Lost a device or shared a computer? Sign out everywhere, including here.
          </p>
        </div>
        <Button size="sm" variant="outline" onClick={() => setConfirmSignOut(true)} disabled={busy}>
          <LogOut className="h-4 w-4" /> Sign out everywhere
        </Button>
      </div>

      <AlertDialog open={confirmSignOut} onOpenChange={setConfirmSignOut}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Sign out on every device?</AlertDialogTitle>
            <AlertDialogDescription>
              Every session ends, this one included. API keys keep working.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={signOutEverywhere}>Sign out everywhere</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
