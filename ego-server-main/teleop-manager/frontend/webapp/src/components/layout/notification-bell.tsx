import { Bell, UserPlus, Upload, ShieldAlert, Monitor, CheckCircle2 } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { useState } from "react";
import { useRole } from "@/hooks/use-role";
import { useAdminSummary } from "@/lib/api/dashboard";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

const ALERT_ICONS: Record<string, typeof Bell> = {
  users_pending: UserPlus,
  uploads_failed: Upload,
  episodes_flagged: ShieldAlert,
  stations_pending: Monitor,
  collections_completed: CheckCircle2,
};

export function NotificationBell() {
  const { isManagerOrAdmin } = useRole();
  const { data } = useAdminSummary();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  if (!isManagerOrAdmin) return null;

  const alerts = data?.alerts ?? [];
  const totalCount = alerts.reduce((sum, a) => sum + a.count, 0);

  return (
    <DropdownMenu open={open} onOpenChange={setOpen}>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label="Notifications">
          <Bell className="size-4" />
          {totalCount > 0 && (
            <span className="absolute -top-0.5 -right-0.5 flex size-4 items-center justify-center rounded-full bg-destructive text-[10px] font-medium text-destructive-foreground">
              {totalCount > 99 ? "99+" : totalCount}
            </span>
          )}
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuLabel>Notifications</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {alerts.length === 0 ? (
          <div className="px-2 py-4 text-center text-sm text-muted-foreground">
            All clear ✓
          </div>
        ) : (
          alerts.map((alert) => {
            const Icon = ALERT_ICONS[alert.type] ?? Bell;
            return (
              <DropdownMenuItem
                key={alert.type}
                onClick={() => {
                  navigate(alert.link);
                  setOpen(false);
                }}
                className="cursor-pointer"
              >
                <Icon className="size-4 mr-2 shrink-0" />
                <span className="truncate">{alert.message}</span>
              </DropdownMenuItem>
            );
          })
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
