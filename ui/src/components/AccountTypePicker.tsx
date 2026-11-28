import { ACCOUNT_TYPES, type AccountType } from "@/lib/account-type";
import { cn } from "@/lib/utils";

/** Three cards, one per account type. Used on sign-up and in Settings. */
export function AccountTypePicker({
    value,
    onChange,
    disabled = false,
}: {
    value: AccountType;
    onChange: (value: AccountType) => void;
    disabled?: boolean;
}) {
    return (
        <div role="radiogroup" aria-label="Account type" className="grid gap-2">
            {ACCOUNT_TYPES.map((type) => {
                const selected = type.value === value;
                return (
                    <button
                        key={type.value}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        disabled={disabled}
                        onClick={() => onChange(type.value)}
                        className={cn(
                            "rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60",
                            selected ? "border-primary bg-primary/5" : "border-border hover:border-foreground/40",
                        )}
                    >
                        <span className="block text-sm font-medium">{type.label}</span>
                        <span className="mt-0.5 block text-xs text-muted-foreground">{type.description}</span>
                    </button>
                );
            })}
        </div>
    );
}
