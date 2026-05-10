/**
 * Warning banner displayed when the operator's API session token has expired.
 *
 * Per user decision: on token expiry mid-session, show "re-login needed"
 * banner and continue local operations (Dora, cameras, teleop).
 *
 * Uses the same layout pattern as LeaseBanner (rounded-none, border-x-0,
 * positioned between header and content).
 */

import { useAuthStore } from "@/stores/authStore";
import { Alert, AlertDescription, AlertTitle, AlertAction } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { KeyRound } from "lucide-react";

export function TokenExpiryBanner() {
  const tokenExpired = useAuthStore((s) => s.tokenExpired);
  const switchOperator = useAuthStore((s) => s.switchOperator);

  if (!tokenExpired) return null;

  return (
    <Alert
      variant="warning"
      icon={KeyRound}
      className="rounded-none border-x-0 border-t-0 py-2 transition-all duration-300"
    >
      <div className="flex items-center justify-between">
        <div>
          <AlertTitle className="text-[13px] !mb-0">
            Session expired
          </AlertTitle>
          <AlertDescription>
            Please re-login to sync with the API.
          </AlertDescription>
        </div>
        <AlertAction className="!mt-0">
          <Button
            variant="outline"
            size="sm"
            className="h-7 text-[11px] shrink-0"
            onClick={() => switchOperator()}
          >
            Re-login
          </Button>
        </AlertAction>
      </div>
    </Alert>
  );
}
