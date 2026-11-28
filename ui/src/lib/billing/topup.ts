// Self-serve wallet top-up through Razorpay Checkout.
//
// 1. The backend creates a Razorpay order for the amount (it owns the price).
// 2. Razorpay Checkout collects the payment in the browser.
// 3. The checkout signature is sent back to the backend, which verifies it and
//    credits the wallet. A Razorpay webhook credits it too, so a closed tab
//    after payment never loses money; crediting is idempotent per payment.

import {
    confirmTopupRouteApiV1OrganizationsBillingTopupConfirmPost,
    createTopupOrderRouteApiV1OrganizationsBillingTopupOrdersPost,
} from "@/client/sdk.gen";
import { detailFromError } from "@/lib/apiError";
import { BRAND_NAME } from "@/lib/brand";

const CHECKOUT_SCRIPT_URL = "https://checkout.razorpay.com/v1/checkout.js";

// Wallet currency. Amounts in the UI are in rupees; the API takes major units.
export const TOPUP_CURRENCY = "INR";
export const MIN_TOPUP = 100;
export const MAX_TOPUP = 500000;
export const TOPUP_PRESETS = [500, 1000, 2500, 5000, 10000] as const;

export class TopUpCancelledError extends Error {
    constructor() {
        super("Payment was cancelled");
    }
}

interface RazorpaySuccess {
    razorpay_order_id: string;
    razorpay_payment_id: string;
    razorpay_signature: string;
}

interface RazorpayInstance {
    open: () => void;
    on: (event: string, handler: (response: { error?: { description?: string } }) => void) => void;
}

declare global {
    interface Window {
        Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance;
    }
}

let scriptPromise: Promise<void> | null = null;

function loadCheckoutScript(): Promise<void> {
    if (window.Razorpay) return Promise.resolve();
    if (!scriptPromise) {
        scriptPromise = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = CHECKOUT_SCRIPT_URL;
            script.async = true;
            script.onload = () => resolve();
            script.onerror = () => {
                scriptPromise = null;
                reject(new Error("Could not load the payment window. Check your connection."));
            };
            document.body.appendChild(script);
        });
    }
    return scriptPromise;
}

export function formatMoney(amount: number, currency: string = TOPUP_CURRENCY): string {
    return new Intl.NumberFormat("en-IN", {
        style: "currency",
        currency,
        maximumFractionDigits: 2,
    }).format(amount);
}

/** Runs a top-up of `amount` rupees. Resolves once the wallet is credited. */
export async function startTopUp(amount: number, prefill?: { email?: string; name?: string }): Promise<void> {
    const orderResponse = await createTopupOrderRouteApiV1OrganizationsBillingTopupOrdersPost({
        body: { amount },
    });
    if (orderResponse.error || !orderResponse.data) {
        throw new Error(detailFromError(orderResponse.error, "Could not start the payment"));
    }
    const order = orderResponse.data;

    await loadCheckoutScript();
    if (!window.Razorpay) {
        throw new Error("Payment window is unavailable");
    }

    const payment = await new Promise<RazorpaySuccess>((resolve, reject) => {
        const checkout = new window.Razorpay!({
            key: order.key_id,
            order_id: order.order_id,
            amount: order.amount_minor,
            currency: order.currency,
            name: BRAND_NAME,
            description: "Wallet top-up",
            prefill: prefill ?? {},
            theme: { color: "#f0aa46" },
            handler: (response: RazorpaySuccess) => resolve(response),
            modal: { ondismiss: () => reject(new TopUpCancelledError()) },
        });
        checkout.on("payment.failed", (response) => {
            reject(new Error(response.error?.description || "Payment failed"));
        });
        checkout.open();
    });

    const confirmResponse = await confirmTopupRouteApiV1OrganizationsBillingTopupConfirmPost({
        body: payment,
    });
    if (confirmResponse.error) {
        throw new Error(
            detailFromError(
                confirmResponse.error,
                "Payment received but verification failed. It will be credited shortly.",
            ),
        );
    }
}

export interface BonusTier {
  amount: number;
  bonus_percent: number;
}

/** Bonus percent for a payment: the highest tier it reaches (the server applies the same rule). */
export function bonusPercent(amount: number, tiers: BonusTier[] | undefined): number {
  let percent = 0;
  for (const tier of [...(tiers ?? [])].sort((a, b) => a.amount - b.amount)) {
    if (amount >= tier.amount) percent = tier.bonus_percent;
  }
  return percent;
}

/** The packs to offer: one per server tier (so the server config is the only list), else the built-in amounts. */
export function topupPacks(tiers: BonusTier[] | undefined): number[] {
  const amounts = [...new Set((tiers ?? []).map((t) => t.amount))].sort((a, b) => a - b);
  return amounts.length ? amounts : [...TOPUP_PRESETS];
}

/** Credit received for a payment: the amount plus its bonus, floored to whole paise like the server. */
export function creditsFor(amount: number, percent: number): number {
  return Math.floor((Math.round(amount * 100) * (100 + percent)) / 100) / 100;
}
