/**
 * App root — AuthGate → NavShell → Page router.
 *
 * Page navigation is managed by sessionStore.currentPage.
 * The NavShell handles the icon sidebar, shared header, and
 * lifecycle hooks (Dora connection, keyboard shortcuts, uploads).
 *
 * Auto-navigation: when the task context is cleared while on the
 * Record page, go back to Tasks. Operators navigate to recording
 * explicitly from the task detail panel.
 */

import { AuthGate } from "@/components/auth-gate";
import { NavShell } from "@/components/nav-shell";
import { ErrorBoundary } from "@/components/error-boundary";
import { useSessionStore } from "@/stores/sessionStore";
import { useTaskStore } from "@/stores/taskStore";
import { useEffect } from "react";

import { DashboardPage } from "@/pages/dashboard";
import { TasksPage } from "@/pages/tasks";
import { RecordPage } from "@/pages/record";
import { HistoryPage } from "@/pages/history";
import { SettingsPage } from "@/pages/settings";
import { SessionLaunchPage } from "@/pages/session-launch";

import "./App.css";

// ---------------------------------------------------------------------------
// Page router
// ---------------------------------------------------------------------------

function PageRouter() {
  const currentPage = useSessionStore((s) => s.currentPage);
  const navigate = useSessionStore((s) => s.navigate);
  const sessionStatus = useSessionStore((s) => s.sessionStatus);
  const taskContext = useTaskStore((s) => s.taskContext);

  // Auto-navigate: when task is cleared while on record, go back to tasks.
  // Skip when session is running — the record page will attempt context
  // recovery from the Rust backend instead of navigating away.
  useEffect(() => {
    if (!taskContext && currentPage === "record" && sessionStatus !== "running") {
      navigate("tasks");
    }
  }, [taskContext, currentPage, sessionStatus, navigate]);

  switch (currentPage) {
    case "dashboard":
      return <DashboardPage />;
    case "tasks":
      return <TasksPage />;
    case "record":
      return <RecordPage />;
    case "history":
      return <HistoryPage />;
    case "settings":
      return <SettingsPage />;
    case "session-launch":
      return <SessionLaunchPage />;
    default:
      return <DashboardPage />;
  }
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------

function OperatorDashboard() {
  return (
    <NavShell>
      <ErrorBoundary>
        <PageRouter />
      </ErrorBoundary>
    </NavShell>
  );
}

function App() {
  return (
    <ErrorBoundary>
      <AuthGate>
        <OperatorDashboard />
      </AuthGate>
    </ErrorBoundary>
  );
}

export default App;
