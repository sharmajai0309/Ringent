import { Info } from "lucide-react";
import Link from "next/link";

import { cn } from "@/lib/utils";

/**
 * Shown where a top-up button would be when the payment gateway is not configured. It says what is
 * wrong and what the person can actually do, instead of a bare "contact support".
 */
export function PaymentsUnavailableNotice({ className, compact = false }: { className?: string; compact?: boolean }) {
    return (
        <div
            role="status"
            className={cn(
                "flex gap-3 rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200",
                compact && "p-3",
                className,
            )}
        >
            <Info className="mt-0.5 h-4 w-4 flex-shrink-0 text-amber-600 dark:text-amber-400" aria-hidden />
            <div className="space-y-1">
                <p className="font-medium">Online payment is not switched on for this account yet.</p>
                {!compact && (
                    <p>
                        Your balance and call history work as usual, and calls keep running on the balance you have. To add money now,{" "}
                        <Link href="/support" className="font-medium underline underline-offset-2">
                            raise a billing request
                        </Link>{" "}
                        with the amount, and we credit it to your wallet. Account owners can also see the bonus you earn on each pack on this page.
                    </p>
                )}
                {compact && (
                    <p>
                        <Link href="/support" className="font-medium underline underline-offset-2">
                            Raise a billing request
                        </Link>{" "}
                        to add money.
                    </p>
                )}
            </div>
        </div>
    );
}
