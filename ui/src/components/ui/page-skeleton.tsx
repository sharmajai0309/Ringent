import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

type Variant = "cards" | "list" | "table";

/**
 * Placeholder shown while a route loads, in the same frame as the real pages
 * (container, title row, wide Billing-style cards) so nothing jumps when the
 * content arrives. Used by each route's loading.tsx.
 */
export function PageSkeleton({ variant = "cards" }: { variant?: Variant }) {
  return (
    <div className="container mx-auto space-y-6 p-6" role="status" aria-busy="true">
      <span className="sr-only">Loading</span>
      <div className="flex items-start justify-between gap-4">
        <div className="space-y-2">
          <Skeleton className="h-9 w-56" />
          <Skeleton className="h-5 w-80 max-w-full" />
        </div>
        <Skeleton className="h-10 w-32" />
      </div>

      {variant === "cards" && (
        <div className="grid gap-4 md:grid-cols-2">
          {[0, 1, 2, 3].map((i) => (
            <Card key={i}>
              <CardHeader>
                <Skeleton className="h-4 w-32" />
                <Skeleton className="h-9 w-40" />
              </CardHeader>
              <CardContent>
                <Skeleton className="h-4 w-full max-w-xs" />
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {variant === "list" && (
        <div className="space-y-3">
          {[0, 1, 2, 3, 4].map((i) => (
            <Card key={i}>
              <CardContent className="flex items-center justify-between gap-4 p-4">
                <div className="space-y-2">
                  <Skeleton className="h-5 w-48" />
                  <Skeleton className="h-4 w-72 max-w-full" />
                </div>
                <Skeleton className="h-8 w-20" />
              </CardContent>
            </Card>
          ))}
        </div>
      )}

      {variant === "table" && (
        <Card>
          <CardContent className="space-y-3 p-4">
            <Skeleton className="h-9 w-full" />
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
