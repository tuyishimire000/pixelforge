// User detail slide-over panel with Profile and Activity tabs.

import { useState } from "react";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
  SheetDescription,
} from "@/components/ui/sheet";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from "@/components/ui/select";
import { useUser, useUpdateUser, useUserCollections } from "@/lib/api/users";
import { getUserStatus } from "@/components/users/user-columns";
import type { User, UserRole, Collection } from "@/lib/types";
import { toast } from "sonner";
import {
  UserCheck,
  UserX,
  AlertTriangle,
  ShieldCheck,
  Activity,
  FolderOpen,
  Clock,
  TrendingUp,
} from "lucide-react";

// ---- Helpers ----

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function DetailRow({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="flex justify-between items-start py-2 border-b border-border last:border-0">
      <span className="text-sm text-muted-foreground">{label}</span>
      <span className="text-sm text-right max-w-[60%]">{children}</span>
    </div>
  );
}

// ---- Profile Tab ----

function ProfileTab({ user }: { user: User }) {
  const updateMutation = useUpdateUser();
  const [confirmReject, setConfirmReject] = useState(false);
  const [confirmDeactivate, setConfirmDeactivate] = useState(false);
  const status = getUserStatus(user);

  function handleApprove() {
    updateMutation.mutate(
      { id: user.id, payload: { approval_status: "approved" } },
      {
        onSuccess: () => toast.success("Operator approved and can now log in"),
      }
    );
  }

  function handleReject() {
    if (!confirmReject) {
      setConfirmReject(true);
      return;
    }
    updateMutation.mutate(
      { id: user.id, payload: { approval_status: "rejected" } },
      {
        onSuccess: () => {
          toast.success("Registration rejected");
          setConfirmReject(false);
        },
      }
    );
  }

  function handleToggleActive() {
    if (user.is_active && !confirmDeactivate) {
      setConfirmDeactivate(true);
      return;
    }
    updateMutation.mutate(
      { id: user.id, payload: { is_active: !user.is_active } },
      {
        onSuccess: () => {
          toast.success(user.is_active ? "User deactivated" : "User activated");
          setConfirmDeactivate(false);
        },
      }
    );
  }

  function handleRoleChange(newRole: string) {
    updateMutation.mutate(
      { id: user.id, payload: { role: newRole as UserRole } },
      { onSuccess: () => toast.success(`Role changed to ${newRole}`) }
    );
  }

  return (
    <div className="space-y-4">
      <DetailRow label="Display Name">
        <span className="font-medium">{user.display_name}</span>
      </DetailRow>

      <DetailRow label="Email">
        <span className="text-sm">{user.email}</span>
      </DetailRow>

      <DetailRow label="Status">
        <Badge variant="inline" className={status.className}>
          {status.label}
        </Badge>
      </DetailRow>

      <DetailRow label="Created">
        {formatDate(user.created_at)}
      </DetailRow>

      {/* Approval section for pending users */}
      {user.approval_status === "pending" && (
        <Alert className="border-amber-500/30 bg-amber-500/5">
          <AlertTriangle className="size-4 text-amber-600" />
          <AlertTitle>Awaiting Approval</AlertTitle>
          <AlertDescription>
            This operator self-registered and is waiting for your approval.
          </AlertDescription>
          <div className="col-start-2 flex gap-2 mt-3">
            <Button
              size="sm"
              variant="highlight"
              disabled={updateMutation.isPending}
              onClick={handleApprove}
            >
              <UserCheck className="size-3.5" />
              Approve
            </Button>
            {confirmReject ? (
              <div className="flex gap-2 items-center">
                <span className="text-xs text-muted-foreground">
                  Reject this registration?
                </span>
                <Button
                  size="xs"
                  variant="destructive"
                  disabled={updateMutation.isPending}
                  onClick={handleReject}
                >
                  Confirm
                </Button>
                <Button
                  size="xs"
                  variant="ghost"
                  onClick={() => setConfirmReject(false)}
                >
                  Cancel
                </Button>
              </div>
            ) : (
              <Button
                size="sm"
                variant="destructive"
                disabled={updateMutation.isPending}
                onClick={handleReject}
              >
                <UserX className="size-3.5" />
                Reject
              </Button>
            )}
          </div>
        </Alert>
      )}

      {/* Rejected banner */}
      {user.approval_status === "rejected" && (
        <Alert variant="destructive">
          <UserX className="size-4" />
          <AlertTitle>Registration Rejected</AlertTitle>
          <AlertDescription>
            This user's registration was rejected and they cannot log in.
          </AlertDescription>
          <div className="col-start-2 mt-3">
            <Button
              size="sm"
              variant="highlight"
              disabled={updateMutation.isPending}
              onClick={handleApprove}
            >
              <ShieldCheck className="size-3.5" />
              Re-approve
            </Button>
          </div>
        </Alert>
      )}

      {/* Active/inactive toggle for approved users */}
      {user.approval_status === "approved" && (
        <div className="space-y-2">
          {confirmDeactivate ? (
            <Alert>
              <AlertTriangle className="size-4 text-amber-600" />
              <AlertTitle>Deactivate User?</AlertTitle>
              <AlertDescription>
                Deactivating will prevent this user from logging in. Continue?
              </AlertDescription>
              <div className="col-start-2 flex gap-2 mt-3">
                <Button
                  size="sm"
                  variant="destructive"
                  disabled={updateMutation.isPending}
                  onClick={handleToggleActive}
                >
                  Deactivate
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setConfirmDeactivate(false)}
                >
                  Cancel
                </Button>
              </div>
            </Alert>
          ) : (
            <DetailRow label="Account">
              <Button
                size="xs"
                variant={user.is_active ? "outline" : "highlight"}
                disabled={updateMutation.isPending}
                onClick={handleToggleActive}
              >
                {user.is_active ? "Deactivate" : "Activate"}
              </Button>
            </DetailRow>
          )}
        </div>
      )}

      {/* Role selector */}
      <DetailRow label="Role">
        <Select
          value={user.role}
          onValueChange={handleRoleChange}
          disabled={updateMutation.isPending}
        >
          <SelectTrigger className="w-[140px] h-8 text-xs">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="operator">Operator</SelectItem>
            <SelectItem value="manager">Manager</SelectItem>
            <SelectItem value="admin">Admin</SelectItem>
          </SelectContent>
        </Select>
      </DetailRow>
    </div>
  );
}

// ---- Activity Tab ----

function StatCard({
  icon: Icon,
  label,
  value,
  isLoading,
}: {
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  value: string | number;
  isLoading: boolean;
}) {
  return (
    <Card>
      <CardContent className="p-4">
        <div className="flex items-center gap-2 mb-1">
          <Icon className="size-3.5 text-muted-foreground" />
          <span className="text-xs text-muted-foreground">{label}</span>
        </div>
        {isLoading ? (
          <Skeleton className="h-6 w-16 mt-1" />
        ) : (
          <span className="text-xl font-semibold">{value}</span>
        )}
      </CardContent>
    </Card>
  );
}

function ActivityTab({ userId }: { userId: string }) {
  const { data: collections, isLoading } = useUserCollections(userId);

  const activeCollections = collections?.filter(
    (c) => c.status === "in_progress" || c.status === "assigned"
  ).length ?? 0;

  const totalEpisodes = collections?.reduce(
    (sum, c) => sum + c.completed_episodes,
    0
  ) ?? 0;

  return (
    <div className="space-y-4">
      {/* Stats grid */}
      <div className="grid grid-cols-2 gap-3">
        <StatCard
          icon={Activity}
          label="Total Episodes"
          value={totalEpisodes}
          isLoading={isLoading}
        />
        <StatCard
          icon={FolderOpen}
          label="Active Collections"
          value={activeCollections}
          isLoading={isLoading}
        />
        <StatCard
          icon={Clock}
          label="Avg Duration"
          value="N/A"
          isLoading={isLoading}
        />
        <StatCard
          icon={TrendingUp}
          label="Episodes/Day"
          value="N/A"
          isLoading={isLoading}
        />
      </div>

      {/* Recent collections */}
      <div>
        <h4 className="text-sm font-medium mb-2">Assigned Collections</h4>
        {isLoading ? (
          <div className="space-y-2">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : !collections || collections.length === 0 ? (
          <p className="text-sm text-muted-foreground py-4 text-center">
            No collections assigned to this operator.
          </p>
        ) : (
          <ScrollArea className="h-[calc(100vh-480px)]">
            <div className="space-y-2 pr-4">
              {collections.map((col) => (
                <CollectionRow key={col.id} collection={col} />
              ))}
            </div>
          </ScrollArea>
        )}
      </div>
    </div>
  );
}

function CollectionRow({ collection }: { collection: Collection }) {
  const progress =
    collection.target_episodes > 0
      ? Math.round(
          (collection.completed_episodes / collection.target_episodes) * 100
        )
      : 0;

  return (
    <div className="flex items-center justify-between rounded-lg border border-border p-3">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium truncate">
          {collection.name || `Collection ${collection.id.slice(0, 8)}`}
        </p>
        <p className="text-xs text-muted-foreground">
          {collection.completed_episodes}/{collection.target_episodes} episodes
        </p>
      </div>
      <div className="flex items-center gap-2 ml-3">
        <div className="w-16 h-1.5 rounded-full bg-surface overflow-hidden">
          <div
            className="h-full rounded-full bg-highlight"
            style={{ width: `${Math.min(progress, 100)}%` }}
          />
        </div>
        <span className="text-xs text-muted-foreground w-8 text-right">
          {progress}%
        </span>
      </div>
    </div>
  );
}

// ---- Main Panel ----

interface UserDetailPanelProps {
  userId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

export function UserDetailPanel({
  userId,
  open,
  onOpenChange,
}: UserDetailPanelProps) {
  const { data: user, isLoading } = useUser(userId);

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side="right"
        className="w-[540px] sm:max-w-[540px] overflow-y-auto"
      >
        {isLoading || !user ? (
          <SheetHeader>
            <SheetTitle>
              <Skeleton className="h-6 w-40" />
            </SheetTitle>
            <div className="text-muted-foreground text-sm">
              <Skeleton className="h-4 w-60" />
            </div>
          </SheetHeader>
        ) : (
          <>
            <SheetHeader>
              <SheetTitle>{user.display_name}</SheetTitle>
              <SheetDescription>User profile and activity</SheetDescription>
            </SheetHeader>

            <div className="px-4 pb-4">
              <Tabs defaultValue="profile">
                <TabsList className="w-full">
                  <TabsTrigger value="profile" className="flex-1">
                    Profile
                  </TabsTrigger>
                  <TabsTrigger value="activity" className="flex-1">
                    Activity
                  </TabsTrigger>
                </TabsList>

                <TabsContent value="profile">
                  <ProfileTab user={user} />
                </TabsContent>

                <TabsContent value="activity">
                  <ActivityTab userId={user.id} />
                </TabsContent>
              </Tabs>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
