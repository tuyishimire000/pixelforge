import type { ReactNode } from "react";
import { AppShell } from "@/components/layout/app-shell";
import { useStationWebSocket } from "@/hooks/use-websocket";

interface DashboardLayoutProps {
  children: ReactNode;
}

/**
 * Layout wrapper for all authenticated dashboard pages.
 * Renders children inside the AppShell (sidebar + top bar).
 * Auth guard is handled separately by the router (plan 06-03).
 * WebSocket connection is established here so it's shared across all pages.
 */
export function DashboardLayout({ children }: DashboardLayoutProps) {
  useStationWebSocket();
  return <AppShell>{children}</AppShell>;
}
