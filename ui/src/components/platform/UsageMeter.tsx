import { Progress } from "@/components/ui/progress";
import { meterPercent, METERS,type Snapshot } from "@/lib/platform";
import { cn } from "@/lib/utils";

/** What the plan allows next to what is used. No limit on the plan reads "No limit", not an empty bar. */
export function UsageMeters({ snapshot }: { snapshot: Snapshot }) {
    return (
        <dl className="grid gap-4 sm:grid-cols-2">
            {METERS.filter(({ key }) => key !== "included_minutes" || snapshot.limits.included_minutes !== undefined).map(({ key, label, unit }) => {
                const used = snapshot.used[key];
                const limit = snapshot.limits[key];
                const percent = meterPercent(used, limit);
                return (
                    <div key={key} className="space-y-1.5">
                        <div className="flex items-baseline justify-between gap-2 text-sm">
                            <dt className="text-muted-foreground">{label}</dt>
                            <dd className="font-medium tabular-nums">
                                {used}{unit}{limit !== undefined ? ` of ${limit}${unit}` : " · No limit"}
                            </dd>
                        </div>
                        {percent !== null && (
                            <Progress
                                value={percent}
                                aria-label={`${label}: ${percent}% used`}
                                className={cn(percent >= 100 ? "[&>div]:bg-red-600" : percent >= 80 ? "[&>div]:bg-amber-500" : "")}
                            />
                        )}
                    </div>
                );
            })}
        </dl>
    );
}
