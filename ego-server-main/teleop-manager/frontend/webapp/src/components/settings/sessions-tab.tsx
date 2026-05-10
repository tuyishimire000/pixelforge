import { useState } from "react";
import { LogOut, Monitor } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  useSessions,
  useRevokeSession,
  useRevokeAllSessions,
  type SessionInfo,
} from "@/lib/api/auth";

function parseUserAgent(ua: string | null): string {
  if (!ua) return "Unknown";
  // Browser detection
  let browser = "Unknown Browser";
  if (/Edg\//i.test(ua)) browser = "Edge";
  else if (/OPR\//i.test(ua) || /Opera/i.test(ua)) browser = "Opera";
  else if (/Chrome\//i.test(ua)) browser = "Chrome";
  else if (/Safari\//i.test(ua) && !/Chrome/i.test(ua)) browser = "Safari";
  else if (/Firefox\//i.test(ua)) browser = "Firefox";
  // OS detection
  let os = "Unknown OS";
  if (/Windows/i.test(ua)) os = "Windows";
  else if (/Mac OS X|macOS/i.test(ua)) os = "macOS";
  else if (/Linux/i.test(ua)) os = "Linux";
  else if (/Android/i.test(ua)) os = "Android";
  else if (/iPhone|iPad/i.test(ua)) os = "iOS";
  return `${browser} on ${os}`;
}

function timeAgo(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(dateStr).toLocaleDateString();
}

export function SessionsTab() {
  const { data: sessions = [], isLoading } = useSessions();
  const revokeMutation = useRevokeSession();
  const revokeAllMutation = useRevokeAllSessions();
  const [revokeTarget, setRevokeTarget] = useState<SessionInfo | null>(null);
  const [showRevokeAll, setShowRevokeAll] = useState(false);

  const otherSessions = sessions.filter((s) => !s.is_current);

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-semibold">Active Sessions</h3>
          <p className="text-sm text-muted-foreground mt-1">
            Manage your active login sessions across devices
          </p>
        </div>
        {otherSessions.length > 0 && (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowRevokeAll(true)}
            disabled={revokeAllMutation.isPending}
          >
            <LogOut className="size-4 mr-1.5" />
            Revoke all other sessions
          </Button>
        )}
      </div>

      <Card>
        <CardContent className="p-0">
          {isLoading ? (
            <div className="p-6 text-center text-muted-foreground">Loading sessions...</div>
          ) : sessions.length === 0 ? (
            <div className="p-6 text-center text-muted-foreground">No active sessions</div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Device</TableHead>
                  <TableHead>IP Address</TableHead>
                  <TableHead>First seen</TableHead>
                  <TableHead>Last active</TableHead>
                  <TableHead className="w-[100px]">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {sessions.map((session) => (
                  <TableRow key={session.id} className={session.is_current ? "bg-muted/40" : undefined}>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        <Monitor className="size-4 text-muted-foreground shrink-0" />
                        <span className="font-medium">{parseUserAgent(session.user_agent)}</span>
                        {session.is_current && (
                          <Badge variant="chip" className="bg-green-500/20 text-green-600 dark:text-green-400 text-xs">
                            Current
                          </Badge>
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="text-muted-foreground font-mono text-sm">
                      {session.ip_address || "\u2014"}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-sm">
                      {timeAgo(session.created_at)}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-sm">
                      {timeAgo(session.last_used_at)}
                    </TableCell>
                    <TableCell>
                      {!session.is_current && (
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-destructive hover:text-destructive"
                          onClick={() => setRevokeTarget(session)}
                          disabled={revokeMutation.isPending}
                        >
                          Revoke
                        </Button>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {/* Revoke single session confirmation */}
      <AlertDialog open={!!revokeTarget} onOpenChange={(open) => !open && setRevokeTarget(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Revoke session?</AlertDialogTitle>
            <AlertDialogDescription>
              This will log out the session on {parseUserAgent(revokeTarget?.user_agent ?? null)}
              {revokeTarget?.ip_address ? ` (${revokeTarget.ip_address})` : ""}.
              That device will need to log in again.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={async () => {
                if (!revokeTarget) return;
                try {
                  await revokeMutation.mutateAsync(revokeTarget.id);
                  toast.success("Session revoked");
                } catch {
                  toast.error("Failed to revoke session");
                }
                setRevokeTarget(null);
              }}
            >
              Revoke
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Revoke all other sessions confirmation */}
      <AlertDialog open={showRevokeAll} onOpenChange={setShowRevokeAll}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Revoke all other sessions?</AlertDialogTitle>
            <AlertDialogDescription>
              This will log out {otherSessions.length} other {otherSessions.length === 1 ? "session" : "sessions"}.
              Only your current session will remain active.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-white hover:bg-destructive/90"
              onClick={async () => {
                try {
                  const result = await revokeAllMutation.mutateAsync();
                  toast.success(`${result.revoked} session${result.revoked === 1 ? "" : "s"} revoked`);
                } catch {
                  toast.error("Failed to revoke sessions");
                }
                setShowRevokeAll(false);
              }}
            >
              Revoke all
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
