import "@fontsource-variable/dm-sans";
import "@fontsource/dm-serif-display";
import "@fontsource-variable/jetbrains-mono";

import { lazy, Suspense } from "react";
import { BrowserRouter, Routes, Route, Navigate, Outlet } from "react-router-dom";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { ThemeProvider } from "@/providers/theme-provider";
import { QueryProvider } from "@/providers/query-provider";
import { AuthProvider } from "@/providers/auth-provider";
import { BreadcrumbProvider } from "@/providers/breadcrumb-provider";
import { AuthGuard } from "@/components/auth-guard";
import { DashboardLayout } from "@/components/layout/dashboard-layout";
import { RoleGuard } from "@/components/role-guard";
import "./index.css";

// Eagerly loaded: critical auth path
import LoginPage from "@/pages/login";
import AcceptInvitePage from "@/pages/accept-invite";
import ForgotPasswordPage from "@/pages/forgot-password";
import ResetPasswordPage from "@/pages/reset-password";

// Lazy loaded: only fetched when the route is visited
const OverviewPage = lazy(() => import("@/pages/overview").then(m => ({ default: m.OverviewPage })));
const TasksPage = lazy(() => import("@/pages/tasks").then(m => ({ default: m.TasksPage })));
const StationsPage = lazy(() => import("@/pages/stations").then(m => ({ default: m.StationsPage })));
const StationDetailPage = lazy(() => import("@/pages/station-detail").then(m => ({ default: m.StationDetailPage })));
const TaskDetailPage = lazy(() => import("@/pages/task-detail").then(m => ({ default: m.TaskDetailPage })));
const ArchivedTasksPage = lazy(() => import("@/pages/archived-tasks").then(m => ({ default: m.ArchivedTasksPage })));
const CollectionDetailPage = lazy(() => import("@/pages/collection-detail").then(m => ({ default: m.CollectionDetailPage })));
const QcDashboardPage = lazy(() => import("@/pages/qc-dashboard").then(m => ({ default: m.QcDashboardPage })));
const QcReviewPage = lazy(() => import("@/pages/qc-review").then(m => ({ default: m.QcReviewPage })));
const QcCollectionReviewPage = lazy(() => import("@/pages/qc-collection-review").then(m => ({ default: m.QcCollectionReviewPage })));
const UploadsPage = lazy(() => import("@/pages/uploads").then(m => ({ default: m.UploadsPage })));
const UsersPage = lazy(() => import("@/pages/users").then(m => ({ default: m.UsersPage })));
const AssignmentDetailPage = lazy(() => import("@/pages/assignment-detail").then(m => ({ default: m.AssignmentDetailPage })));
const ModelsPage = lazy(() => import("@/pages/models").then(m => ({ default: m.ModelsPage })));
const ModelDetailPage = lazy(() => import("@/pages/model-detail").then(m => ({ default: m.ModelDetailPage })));
const AnnotationQueuePage = lazy(() => import("@/pages/annotation-queue").then(m => ({ default: m.AnnotationQueuePage })));
const AnnotationReviewPage = lazy(() => import("@/pages/annotation-review").then(m => ({ default: m.AnnotationReviewPage })));
const MyWorkPage = lazy(() => import("@/pages/my-work").then(m => ({ default: m.MyWorkPage })));
const AnnotationEditorPage = lazy(() => import("@/pages/annotation-editor").then(m => ({ default: m.AnnotationEditorPage })));
const SettingsPage = lazy(() => import("@/pages/settings").then(m => ({ default: m.SettingsPage })));
const EgoDatasetsPage = lazy(() => import("@/pages/ego-datasets").then(m => ({ default: m.EgoDatasetsPage })));
const EgoDatasetDetailPage = lazy(() => import("@/pages/ego-dataset-detail").then(m => ({ default: m.EgoDatasetDetailPage })));
const EgoEpisodeReviewPage = lazy(() => import("@/pages/ego-episode-review").then(m => ({ default: m.EgoEpisodeReviewPage })));
const ShowcaseManagementPage = lazy(() => import("@/pages/showcase-management").then(m => ({ default: m.ShowcaseManagementPage })));
const DatasetsPage = lazy(() => import("@/pages/datasets").then(m => ({ default: m.DatasetsPage })));
const ShiftSchedulerPage = lazy(() => import("@/pages/shift-scheduler").then(m => ({ default: m.ShiftSchedulerPage })));
const ShiftDetailPage = lazy(() => import("@/pages/shift-detail").then(m => ({ default: m.ShiftDetailPage })));
const ProductivityPage = lazy(() => import("@/pages/productivity").then(m => ({ default: m.ProductivityPage })));
const EgoSegmentReviewPage = lazy(() => import("@/pages/ego-segment-review").then(m => ({ default: m.EgoSegmentReviewPage })));
import { EgoLayout } from "@/components/ego/ego-layout";
import { EgoReviewRedirect } from "@/components/ego/ego-review-redirect";

// Authenticated app shell: auth guard + dashboard layout + router outlet
function AppShell() {
  return (
    <AuthGuard>
      <DashboardLayout>
        <Suspense>
          <Outlet />
        </Suspense>
      </DashboardLayout>
    </AuthGuard>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <QueryProvider>
        <AuthProvider>
          <ThemeProvider defaultTheme="system">
            <BreadcrumbProvider>
            <TooltipProvider>
              <div className="app-gradient">
                <Routes>
                  {/* Login and auth pages render outside the dashboard shell (no sidebar) */}
                  <Route path="/login" element={<LoginPage />} />
                  <Route path="/invite/:token" element={<AcceptInvitePage />} />
                  <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                  <Route path="/reset-password/:token" element={<ResetPasswordPage />} />

                  {/* Standalone authenticated pages (no sidebar/dashboard chrome) */}
                  <Route element={<AuthGuard><Suspense><Outlet /></Suspense></AuthGuard>}>
                    <Route path="/ego/segment" element={<EgoSegmentReviewPage />} />
                  </Route>

                  {/* All authenticated routes render inside the dashboard shell */}
                  <Route element={<AppShell />}>
                    <Route index element={<OverviewPage />} />
                    <Route path="/my/work" element={<MyWorkPage />} />
                    <Route path="/my/assignments" element={<Navigate to="/my/work" replace />} />
                    <Route path="/my/assignments/qc/:collectionId" element={<QcCollectionReviewPage />} />
                    <Route path="/my/assignments/:collectionId" element={<AssignmentDetailPage />} />
                    <Route path="/tasks" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><TasksPage /></RoleGuard>} />
                    <Route path="/tasks/archived" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ArchivedTasksPage /></RoleGuard>} />
                    <Route path="/tasks/:taskId" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><TaskDetailPage /></RoleGuard>} />
                    <Route path="/collections" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><Navigate to="/tasks" replace /></RoleGuard>} />
                    <Route path="/collections/:collectionId" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><CollectionDetailPage /></RoleGuard>} />
                    <Route path="/stations" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><StationsPage /></RoleGuard>} />
                    <Route path="/stations/:stationId" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><StationDetailPage /></RoleGuard>} />
                    <Route path="/models" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ModelsPage /></RoleGuard>} />
                    <Route path="/models/:modelId" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ModelDetailPage /></RoleGuard>} />
                    {/* Annotation routes */}
                    <Route path="/annotations/queue" element={<AnnotationQueuePage />} />
                    <Route path="/annotations/review" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><AnnotationReviewPage /></RoleGuard>} />
                    <Route path="/annotations/editor/:episodeId" element={<AnnotationEditorPage />} />
                    <Route path="/qc" element={<QcDashboardPage />} />
                    <Route path="/qc/assigned" element={<Navigate to="/my/work" replace />} />
                    <Route path="/qc/task/:taskId" element={<Navigate to="/tasks" replace />} />
                    <Route path="/qc/:qcId" element={<QcReviewPage />} />
                    {/* Ego data routes — wrapped in sidebar layout */}
                    <Route path="/ego" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><EgoLayout /></RoleGuard>}>
                      <Route index element={<EgoDatasetsPage />} />
                      <Route path="review" element={<EgoReviewRedirect />} />
                      <Route path="pipeline" element={<Navigate to="/showcase" replace />} />
                      <Route path="episodes/:episodeId" element={<EgoEpisodeReviewPage />} />
                      <Route path=":datasetId" element={<EgoDatasetDetailPage />} />
                    </Route>
                    <Route path="/schedules" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ShiftSchedulerPage /></RoleGuard>} />
                    <Route path="/schedules/:date/:shiftType" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ShiftDetailPage /></RoleGuard>} />
                    <Route path="/productivity" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ProductivityPage /></RoleGuard>} />
                    <Route path="/datasets" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><DatasetsPage /></RoleGuard>} />
                    <Route path="/showcase" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><ShowcaseManagementPage /></RoleGuard>} />
                    <Route path="/uploads" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><UploadsPage /></RoleGuard>} />
                    <Route path="/users" element={<RoleGuard roles={["admin", "manager"]} redirectTo="/"><UsersPage /></RoleGuard>} />
                    <Route path="/settings" element={<SettingsPage />} />
                    <Route path="*" element={<Navigate to="/" replace />} />
                  </Route>
                </Routes>
                <Toaster />
              </div>
            </TooltipProvider>
            </BreadcrumbProvider>
          </ThemeProvider>
        </AuthProvider>
      </QueryProvider>
    </BrowserRouter>
  );
}

export default App;
