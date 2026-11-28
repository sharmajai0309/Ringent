"use client";

// Compact self-serve "Add Credits" control. Preset chips + a custom amount live
// in a popover; buying opens Razorpay Checkout via @/lib/billing/topup and the
// wallet is credited once the backend verifies the payment.

import posthog from "posthog-js";
import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { PostHogEvent } from "@/constants/posthog-events";
import {
  bonusPercent,
  type BonusTier,
  creditsFor,
  formatMoney,
  MAX_TOPUP,
  MIN_TOPUP,
  startTopUp,
  TopUpCancelledError,
  topupPacks,
} from "@/lib/billing/topup";
import { cn } from "@/lib/utils";

// Whole rupees only; rejects non-positive / non-finite input.
const parseAmount = (raw: string): number | null => {
  const n = Number(raw);
  if (!Number.isFinite(n) || n <= 0) return null;
  return Math.round(n);
};

interface BuyCreditsControlProps {
  className?: string;
  minTopUp?: number;
  /** Bonus credit tiers from the server; a payment gets the highest tier it reaches. */
  bonusTiers?: BonusTier[];
  prefillEmail?: string;
  onSuccess?: () => void;
}

export function BuyCreditsControl({ className, minTopUp, bonusTiers, prefillEmail, onSuccess }: BuyCreditsControlProps) {
  const minimum = Math.max(minTopUp ?? MIN_TOPUP, 1);
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState<number | null>(null);
  const [custom, setCustom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const customAmount = custom.trim() ? parseAmount(custom) : null;
  const amount = customAmount ?? selected;
  const valid = amount != null && amount >= minimum && amount <= MAX_TOPUP;
  const percent = amount != null ? bonusPercent(amount, bonusTiers) : 0;

  const selectPreset = (value: number) => {
    setSelected(value);
    setCustom("");
    setError(null);
    posthog.capture(PostHogEvent.BUY_CREDITS_AMOUNT_SELECTED, { amount: value });
  };

  const onBuy = async () => {
    if (!valid || amount == null) return;
    setBusy(true);
    setError(null);
    posthog.capture(PostHogEvent.BUY_CREDITS_CLICKED, { amount });
    try {
      await startTopUp(amount, prefillEmail ? { email: prefillEmail } : undefined);
      toast.success(`${formatMoney(amount)} added to your wallet`);
      setOpen(false);
      setSelected(null);
      setCustom("");
      onSuccess?.();
    } catch (err) {
      if (!(err instanceof TopUpCancelledError)) {
        setError(err instanceof Error ? err.message : "Payment failed");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          type="button"
          className={cn(
            "bg-cta text-cta-foreground shadow-xs hover:bg-cta/90 focus-visible:ring-cta/50",
            className,
          )}
        >
          Add Credits
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 space-y-3">
        <div className="space-y-0.5">
          <p className="text-sm font-medium">Top up your wallet</p>
          <p className="text-xs text-muted-foreground">
            Pay with UPI, cards or netbanking (min {formatMoney(minimum)}).
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {topupPacks(bonusTiers).filter((value) => value >= minimum).map((value) => (
            <button
              key={value}
              type="button"
              onClick={() => selectPreset(value)}
              aria-pressed={selected === value}
              className={cn(
                "rounded-md border px-3 py-1.5 text-sm font-medium transition-colors",
                "border-input text-foreground hover:bg-accent",
                selected === value && "border-cta bg-cta/10 text-foreground ring-1 ring-cta/40",
              )}
            >
              {formatMoney(value)}
              {bonusTiers && bonusTiers.length > 0 && (
                <span
                  className={cn(
                    "ml-1 text-xs font-normal",
                    bonusPercent(value, bonusTiers) > 0
                      ? "text-green-700 dark:text-green-400"
                      : "text-muted-foreground",
                  )}
                >
                  {bonusPercent(value, bonusTiers) > 0 ? `+${bonusPercent(value, bonusTiers)}%` : "0%"}
                </span>
              )}
            </button>
          ))}
          <div className="relative">
            <span className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-sm text-muted-foreground">
              ₹
            </span>
            <Input
              inputMode="numeric"
              value={custom}
              onChange={(e) => {
                setCustom(e.target.value);
                setSelected(null);
                setError(null);
              }}
              placeholder="Custom"
              aria-label={`Custom amount (min ${formatMoney(minimum)})`}
              className="h-9 w-28 pl-6"
            />
          </div>
        </div>

        {valid && amount != null && (
          <p role="status" className="text-xs text-green-700 dark:text-green-400">
            You pay {formatMoney(amount)} and get {formatMoney(creditsFor(amount, percent))} in credits
            {percent > 0 ? ` (${percent}% bonus)` : ""}.
          </p>
        )}

        {error && <p className="text-xs text-destructive">{error}</p>}

        <Button
          type="button"
          onClick={onBuy}
          disabled={!valid || busy}
          className="w-full bg-cta text-cta-foreground shadow-xs hover:bg-cta/90 focus-visible:ring-cta/50"
        >
          {busy ? "Processing…" : valid && amount != null ? `Pay ${formatMoney(amount)}` : "Add Credits"}
        </Button>
      </PopoverContent>
    </Popover>
  );
}
