interface PendingApprovalProps {
  stationName: string;
  stationId: string;
}

export function PendingApproval({ stationName, stationId }: PendingApprovalProps) {
  return (
    <div className="flex h-screen items-center justify-center bg-background app-gradient">
      <div className="w-full max-w-md p-8 text-center space-y-6">
        <div className="w-12 h-12 border-2 border-primary border-t-transparent rounded-full animate-spin mx-auto" />

        <div className="space-y-2">
          <h1 className="text-2xl font-bold">Waiting for Approval</h1>
          <p className="text-sm text-muted-foreground">
            This device has been registered and is waiting for admin approval.
          </p>
        </div>

        <div className="bg-muted/50 rounded-lg p-4 space-y-1 text-sm">
          <div className="flex justify-between">
            <span className="text-muted-foreground">Device</span>
            <span className="font-medium">{stationName}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-muted-foreground">Station ID</span>
            <span className="font-mono text-xs">{stationId.slice(0, 8)}...</span>
          </div>
        </div>

        <p className="text-xs text-muted-foreground">
          Ask a manager to approve this device in the dashboard. This page will
          update automatically.
        </p>
      </div>
    </div>
  );
}
