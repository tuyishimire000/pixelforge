import type { User } from "@/lib/types";

export function getSchedulableUsers(users: User[]): User[] {
  return users.filter(
    (u) => ["operator", "admin", "manager"].includes(u.role) && u.is_active,
  );
}
