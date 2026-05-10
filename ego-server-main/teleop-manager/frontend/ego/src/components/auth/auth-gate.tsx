import { useEffect } from "react";
import { useAuthStore } from "@/stores/auth-store";
import { SetupWizard } from "./setup-wizard";
import { PendingApproval } from "./pending-approval";
import { LoginScreen } from "./login-screen";

interface AuthGateProps {
  children: React.ReactNode;
}

export function AuthGate({ children }: AuthGateProps) {
  const authState = useAuthStore((s) => s.authState);
  const loading = useAuthStore((s) => s.loading);
  const initialize = useAuthStore((s) => s.initialize);
  const checkApproval = useAuthStore((s) => s.checkApproval);

  useEffect(() => {
    initialize();
  }, [initialize]);

  // Poll approval status when pending
  useEffect(() => {
    if (authState.status !== "pending") return;

    const interval = setInterval(() => {
      checkApproval();
    }, 5000);

    return () => clearInterval(interval);
  }, [authState.status, checkApproval]);

  if (loading) {
    return (
      <div className="flex h-screen items-center justify-center bg-background app-gradient">
        <div className="text-center space-y-3">
          <div className="w-8 h-8 border-2 border-primary border-t-transparent rounded-full animate-spin mx-auto" />
          <p className="text-sm text-muted-foreground">Initializing...</p>
        </div>
      </div>
    );
  }

  switch (authState.status) {
    case "unregistered":
      return <SetupWizard />;
    case "pending":
      return <PendingApproval stationName={authState.station_name} stationId={authState.station_id} />;
    case "registered":
      return <LoginScreen />;
    case "active":
      return <>{children}</>;
  }
}
