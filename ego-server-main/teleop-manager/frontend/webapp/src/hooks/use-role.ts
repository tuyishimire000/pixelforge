import { useAuth } from "@/providers/auth-provider";

export function useRole() {
  const { user } = useAuth();
  const role = user?.role ?? "operator";

  return {
    role,
    isAdmin: role === "admin",
    isManager: role === "manager",
    isOperator: role === "operator",
    isManagerOrAdmin: role === "admin" || role === "manager",
  };
}
