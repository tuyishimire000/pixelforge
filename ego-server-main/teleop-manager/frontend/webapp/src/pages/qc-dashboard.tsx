import { useAuth } from "@/providers/auth-provider";
import { AdminQcDashboard } from "@/components/qc/admin-qc-dashboard";
import { OperatorQcDashboard } from "@/components/qc/operator-qc-dashboard";

export function QcDashboardPage() {
  const { user } = useAuth();

  if (user?.role === "operator") {
    return <OperatorQcDashboard />;
  }

  return <AdminQcDashboard />;
}
