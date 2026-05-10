import { useSearchParams } from "react-router-dom";
import { Settings as SettingsIcon, Bot, Camera, Server, Mail, User as UserIcon, Monitor } from "lucide-react";

import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useAuth } from "@/providers/auth-provider";
import { RobotPresetsTab } from "@/components/settings/robot-presets-tab";
import { CameraModulesTab } from "@/components/settings/camera-modules-tab";
import { InvitationsTab } from "@/components/settings/invitations-tab";
import { AccountTab } from "@/components/settings/account-tab";
import { SessionsTab } from "@/components/settings/sessions-tab";
import { SystemTab } from "@/components/settings/system-tab";

// ---------------------------------------------------------------------------
// Tab management
// ---------------------------------------------------------------------------

const TAB_VALUES = ["presets", "cameras", "invitations", "account", "sessions", "system"] as const;
type TabValue = (typeof TAB_VALUES)[number];

// ---------------------------------------------------------------------------
// Settings Page
// ---------------------------------------------------------------------------

export function SettingsPage() {
  useBreadcrumb([{ label: "Settings" }]);
  const { user } = useAuth();

  const isAdminOrManager = user?.role === "admin" || user?.role === "manager";
  const isAdmin = user?.role === "admin";

  const [searchParams, setSearchParams] = useSearchParams();
  const defaultTab: TabValue = isAdmin ? "presets" : "account";
  const currentTab: TabValue = TAB_VALUES.includes(searchParams.get("tab") as TabValue)
    ? (searchParams.get("tab") as TabValue)
    : defaultTab;

  function onTabChange(value: string) {
    setSearchParams((prev) => {
      const next = new URLSearchParams(prev);
      if (value === "presets") next.delete("tab");
      else next.set("tab", value);
      return next;
    });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-serif font-bold flex items-center gap-2">
          <SettingsIcon className="size-6" /> Settings
        </h1>
        <p className="text-muted-foreground text-sm mt-1">Manage system configuration, presets, and camera modules.</p>
      </div>

      <Tabs value={currentTab} onValueChange={onTabChange}>
        <TabsList>
          {isAdmin && (
            <TabsTrigger value="presets" className="gap-1.5"><Bot className="size-4" /> Robot Presets</TabsTrigger>
          )}
          {isAdmin && (
            <TabsTrigger value="cameras" className="gap-1.5"><Camera className="size-4" /> Camera Modules</TabsTrigger>
          )}
          {isAdminOrManager && (
            <TabsTrigger value="invitations" className="gap-1.5"><Mail className="size-4" /> Invitations</TabsTrigger>
          )}
          <TabsTrigger value="account" className="gap-1.5"><UserIcon className="size-4" /> Account</TabsTrigger>
          <TabsTrigger value="sessions" className="gap-1.5"><Monitor className="size-4" /> Sessions</TabsTrigger>
          {isAdmin && (
            <TabsTrigger value="system" className="gap-1.5"><Server className="size-4" /> System</TabsTrigger>
          )}
        </TabsList>

        {isAdmin && (
          <TabsContent value="presets" className="mt-4">
            <RobotPresetsTab />
          </TabsContent>
        )}
        {isAdmin && (
          <TabsContent value="cameras" className="mt-4">
            <CameraModulesTab />
          </TabsContent>
        )}
        {isAdminOrManager && (
          <TabsContent value="invitations" className="mt-4">
            <InvitationsTab />
          </TabsContent>
        )}
        <TabsContent value="account" className="mt-4">
          <AccountTab />
        </TabsContent>
        <TabsContent value="sessions" className="mt-4">
          <SessionsTab />
        </TabsContent>
        {isAdmin && (
          <TabsContent value="system" className="mt-4">
            <SystemTab />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}
