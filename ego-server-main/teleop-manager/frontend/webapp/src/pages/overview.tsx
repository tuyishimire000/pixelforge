// Dashboard overview: landing page with stats cards and activity feed.

import { useRole } from "@/hooks/use-role";
import { OperatorOverview } from "@/components/dashboard/operator-overview";
import { AdminOverview } from "@/components/dashboard/admin-overview";

export function OverviewPage() {
  const { isOperator } = useRole();

  if (isOperator) {
    return <OperatorOverview />;
  }

  return <AdminOverview />;
}
