/**
 * Operator badge displayed in the header.
 *
 * When an operator is logged in (status "active"), shows the operator's
 * display name with a dropdown providing:
 *   - "Switch Operator" -- reverts to login screen, preserving Dora connection
 *   - "Change Server" -- update API URL (requires restart)
 *   - "Logout" -- full logout
 *
 * When no operator is logged in but the dashboard is visible (status "pending"),
 * shows a "Sign In" button so the user can navigate to the login screen.
 *
 * Uses primitive selectors to avoid re-renders from unrelated auth changes.
 */

import { useState } from "react";
import { useAuthStore } from "@/stores/authStore";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { ChangeServerDialog } from "@/components/change-server-dialog";
import { User, ArrowLeftRight, LogOut, ChevronDown, Server } from "lucide-react";

export function OperatorBadge() {
  const authStatus = useAuthStore((s) => s.auth.status);
  const auth = useAuthStore((s) => s.auth);
  const switchOperator = useAuthStore((s) => s.switchOperator);
  const logout = useAuthStore((s) => s.logout);
  const [serverDialogOpen, setServerDialogOpen] = useState(false);

  // Pending state: station not approved yet -- no login allowed
  if (authStatus === "pending") return null;

  if (authStatus !== "active") return null;

  // Safe narrowing -- status is "active" so these fields exist
  const { operator_name } = auth as Extract<
    typeof auth,
    { status: "active" }
  >;

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="sm"
            className="h-7 gap-1.5 px-2 text-[12px] font-medium"
          >
            <User className="size-3.5" />
            {operator_name}
            <ChevronDown className="size-3 opacity-50" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-44">
          <DropdownMenuItem onClick={() => switchOperator()}>
            <ArrowLeftRight className="size-3.5" />
            Switch Operator
          </DropdownMenuItem>
          <DropdownMenuItem onClick={() => setServerDialogOpen(true)}>
            <Server className="size-3.5" />
            Change Server
          </DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem destructive onClick={() => logout()}>
            <LogOut className="size-3.5" />
            Logout
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <ChangeServerDialog
        open={serverDialogOpen}
        onOpenChange={setServerDialogOpen}
      />
    </>
  );
}
