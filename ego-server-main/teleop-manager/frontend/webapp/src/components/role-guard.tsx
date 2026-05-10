import { Navigate } from "react-router-dom";
import { useRole } from "@/hooks/use-role";
import type { ReactNode } from "react";

interface RoleGuardProps {
  roles: string[];
  children: ReactNode;
  fallback?: ReactNode;
  redirectTo?: string;
}

export function RoleGuard({ roles, children, fallback, redirectTo }: RoleGuardProps) {
  const { role } = useRole();

  if (!roles.includes(role)) {
    if (redirectTo) return <Navigate to={redirectTo} replace />;
    if (fallback) return <>{fallback}</>;
    return null;
  }

  return <>{children}</>;
}
