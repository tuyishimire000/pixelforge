/**
 * Navigation shell — icon sidebar + content area.
 *
 * Replaces the old 3-column single-page layout with page-based navigation.
 * The nav strip is a narrow (56px) icon column on the left edge.
 * Content area renders the active page component.
 */

import { useSessionStore } from "@/stores/sessionStore";
import { useDoraStore } from "@/stores/doraStore";
import { useUploadStore } from "@/stores/uploadStore";
import { useTaskStore } from "@/stores/taskStore";
import { useHardwareStore } from "@/stores/hardwareStore";
import { useKeyboardShortcuts } from "@/hooks/useKeyboardShortcuts";
import { useDoraConnection } from "@/hooks/useDoraConnection";
import { useEffect } from "react";
import type { AppPage } from "@/lib/types";

import { ControlModeBadge } from "@/components/control-mode-badge";
import { ModeToggle } from "@/components/mode-toggle";
import { OperatorBadge } from "@/components/operator-badge";
import { SessionBadge } from "@/components/session-badge";
import { ServiceStatusIndicator } from "@/components/service-status-indicator";
import { PendingSyncsBadge } from "@/components/pending-syncs-badge";
import { EStopButton } from "@/components/e-stop-button";

import {
  LayoutDashboard,
  ClipboardList,
  Video,
  History,
  Settings,
} from "lucide-react";
import { ShortcutHelp } from "@/components/shortcut-help";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Nav items
// ---------------------------------------------------------------------------

interface NavItem {
  page: AppPage;
  icon: React.ComponentType<{ className?: string }>;
  label: string;
  shortcut: string;
}

const NAV_ITEMS: NavItem[] = [
  { page: "dashboard", icon: LayoutDashboard, label: "Dashboard", shortcut: "1" },
  { page: "tasks", icon: ClipboardList, label: "Tasks", shortcut: "2" },
  { page: "record", icon: Video, label: "Record", shortcut: "3" },
  { page: "history", icon: History, label: "History", shortcut: "4" },
  { page: "settings", icon: Settings, label: "Settings", shortcut: "5" },
];

// ---------------------------------------------------------------------------
// Nav icon button
// ---------------------------------------------------------------------------

function NavIcon({ item, isActive }: { item: NavItem; isActive: boolean }) {
  const navigate = useSessionStore((s) => s.navigate);
  const Icon = item.icon;

  return (
    <button
      type="button"
      onClick={() => navigate(item.page)}
      title={`${item.label} (${item.shortcut})`}
      className={cn(
        "relative flex items-center justify-center w-10 h-10 rounded-lg transition-colors",
        isActive
          ? "bg-primary/10 text-primary"
          : "text-muted-foreground hover:text-foreground hover:bg-accent/50",
      )}
    >
      {isActive && (
        <span className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-r-full bg-primary" />
      )}
      <Icon className="size-[18px]" />
    </button>
  );
}

// ---------------------------------------------------------------------------
// Shared header
// ---------------------------------------------------------------------------

function AppHeader() {
  return (
    <header className="sticky top-0 z-40 flex items-center justify-between border-b border-border px-6 py-3 backdrop-blur-[var(--glass-blur)] bg-card">
      <h1 className="font-serif text-xl font-medium tracking-tight">
        Teleop Station
      </h1>
      <div className="flex items-center gap-3">
        <ControlModeBadge />
        <SessionBadge />
        <ServiceStatusIndicator />
        <PendingSyncsBadge />
        <OperatorBadge />
        <ModeToggle />
      </div>
    </header>
  );
}

// ---------------------------------------------------------------------------
// Nav shell
// ---------------------------------------------------------------------------

interface NavShellProps {
  children: React.ReactNode;
}

export function NavShell({ children }: NavShellProps) {
  const currentPage = useSessionStore((s) => s.currentPage);

  // Subscribe to Dora status events and auto-connect on mount
  useDoraConnection();
  // Register app-level keyboard shortcuts
  useKeyboardShortcuts();

  // Resolve recording path from Rust backend (once on mount)
  useEffect(() => {
    useDoraStore.getState().initRecordingPath();
  }, []);

  // Initialize upload store (event listener + polling + initial fetch)
  useEffect(() => {
    useUploadStore.getState().initialize();
    return () => {
      useUploadStore.getState().dispose();
    };
  }, []);

  // Initialize session store (Tauri event listeners)
  useEffect(() => {
    useSessionStore.getState().initialize();
    return () => {
      useSessionStore.getState().dispose();
    };
  }, []);

  // Initialize task store event listeners (sync:drained, connectivity:changed)
  useEffect(() => {
    useTaskStore.getState().startEventListeners();
    return () => {
      useTaskStore.getState().stopEventListeners();
    };
  }, []);

  // Load persisted hardware profile immediately so cameras and assignments
  // are visible on first render, then start background monitor for live state.
  // getHardwareProfile is a pure in-memory read (no OS calls, can't EBUSY).
  useEffect(() => {
    useHardwareStore.getState().loadProfile();
    useHardwareStore.getState().startMonitor();
    return () => {
      useHardwareStore.getState().stopMonitor();
    };
  }, []);

  // Page-level keyboard shortcuts (1-5 for nav)
  useEffect(() => {
    const handleNavKey = (e: KeyboardEvent) => {
      // Don't intercept when typing
      const target = e.target as HTMLElement;
      if (
        target.tagName === "INPUT" ||
        target.tagName === "TEXTAREA" ||
        target.isContentEditable
      ) {
        return;
      }
      // Don't intercept with modifier keys (Ctrl, Alt, Meta)
      if (e.ctrlKey || e.altKey || e.metaKey) return;

      const idx = parseInt(e.key, 10);
      if (idx >= 1 && idx <= NAV_ITEMS.length) {
        e.preventDefault();
        useSessionStore.getState().navigate(NAV_ITEMS[idx - 1].page);
      }
    };
    window.addEventListener("keydown", handleNavKey, true);
    return () => window.removeEventListener("keydown", handleNavKey, true);
  }, []);

  // Hide sidebar on transient full-screen pages
  const hideSidebar = currentPage === "session-launch";

  return (
    <div className="flex flex-col h-screen">
      <AppHeader />
      <div className="flex flex-1 min-h-0">
        {/* Nav sidebar */}
        {!hideSidebar && (
          <nav className="w-14 flex-shrink-0 flex flex-col items-center gap-1 py-3 border-r border-border bg-card/50">
            {NAV_ITEMS.map((item) => (
              <NavIcon
                key={item.page}
                item={item}
                isActive={currentPage === item.page}
              />
            ))}
          </nav>
        )}

        {/* Page content */}
        <main className="flex-1 min-w-0 overflow-y-auto">
          {children}
        </main>
      </div>
      <EStopButton />
      <ShortcutHelp />
    </div>
  );
}
