"use client";

import * as Sentry from "@sentry/nextjs";
import { AlertTriangle, RefreshCw } from "lucide-react";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/**
 * What a route shows when it fails to render. The sidebar and header stay, only the
 * page area is replaced. The raw error text is not shown; the reference id (digest)
 * is, so support can find the report.
 */
export function RouteError({
  error,
  reset,
  title = "This page could not load",
}: {
  error: Error & { digest?: string };
  reset: () => void;
  title?: string;
}) {
  useEffect(() => {
    Sentry.captureException(error);
  }, [error]);

  return (
    <div className="container mx-auto p-6">
      <Card role="alert">
        <CardHeader>
          <CardDescription className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4" aria-hidden />
            Something went wrong
          </CardDescription>
          <CardTitle className="text-3xl">{title}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <p className="text-sm text-muted-foreground">
            Your data is safe. Try again, and if it keeps happening, tell us the reference below.
          </p>
          {error.digest ? (
            <p className="font-mono text-xs text-muted-foreground">Reference: {error.digest}</p>
          ) : null}
          <Button onClick={reset} className="min-h-11">
            <RefreshCw className="mr-2 h-4 w-4" aria-hidden />
            Try again
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
