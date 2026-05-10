import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function SystemTab() {
  const rows: { label: string; value: string }[] = [
    { label: "API Version", value: "v1" },
    { label: "Frontend Build", value: process.env.NODE_ENV ?? "unknown" },
    { label: "Base URL", value: process.env.PUBLIC_API_URL ?? window.location.origin },
  ];

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-base">System Information</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-3 text-sm">
            {rows.map((r) => (
              <div key={r.label} className="contents">
                <dt className="text-muted-foreground font-medium">{r.label}</dt>
                <dd className="font-mono">{r.value}</dd>
              </div>
            ))}
          </dl>
        </CardContent>
      </Card>
      <p className="text-xs text-muted-foreground">
        More settings (QC thresholds, rate limiting, debug mode) will be added here in a future update.
      </p>
    </div>
  );
}
