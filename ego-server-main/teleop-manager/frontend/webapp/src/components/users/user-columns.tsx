// Column definitions for the users DataTable.

import type { ColumnDef } from "@tanstack/react-table";
import type { User } from "@/lib/types";
import { DataTableColumnHeader } from "@/components/data-table/column-header";
import { Badge } from "@/components/ui/badge";
import { TimeAgo } from "@/components/ui/time-ago";

// ---- Helpers ----

function roleLabel(role: string): string {
  return role.charAt(0).toUpperCase() + role.slice(1);
}

function roleBadgeClass(role: string): string {
  switch (role) {
    case "admin":
      return "bg-blue-500/15 text-blue-600";
    case "manager":
      return "bg-highlight-soft text-highlight";
    default:
      return ""; // uses default muted badge colors
  }
}

interface UserStatus {
  label: string;
  className: string;
}

export function getUserStatus(user: User): UserStatus {
  if (user.approval_status === "pending") {
    return { label: "Pending Approval", className: "bg-amber-500/15 text-amber-600" };
  }
  if (user.approval_status === "rejected") {
    return { label: "Rejected", className: "bg-red-500/15 text-red-600" };
  }
  // approved
  if (user.is_active) {
    return { label: "Active", className: "bg-emerald-500/15 text-emerald-600" };
  }
  return { label: "Inactive", className: "bg-zinc-500/15 text-zinc-500" };
}

// ---- Columns ----

export const userColumns: ColumnDef<User, unknown>[] = [
  {
    accessorKey: "display_name",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Name" />
    ),
    cell: ({ row }) => (
      <span className="font-medium">{row.getValue<string>("display_name")}</span>
    ),
  },
  {
    accessorKey: "email",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Email" />
    ),
    cell: ({ row }) => (
      <span className="text-muted-foreground text-sm">
        {row.getValue<string>("email")}
      </span>
    ),
  },
  {
    accessorKey: "role",
    header: "Role",
    cell: ({ row }) => {
      const role = row.getValue<string>("role");
      return (
        <Badge variant="chip" className={roleBadgeClass(role)}>
          {roleLabel(role)}
        </Badge>
      );
    },
    enableSorting: false,
  },
  {
    id: "status",
    header: "Status",
    cell: ({ row }) => {
      const status = getUserStatus(row.original);
      return (
        <Badge variant="inline" className={status.className}>
          {status.label}
        </Badge>
      );
    },
    enableSorting: false,
  },
  {
    accessorKey: "created_at",
    header: ({ column }) => (
      <DataTableColumnHeader column={column} title="Created" />
    ),
    cell: ({ row }) => (
      <TimeAgo date={row.getValue<string>("created_at")} className="text-muted-foreground text-sm" />
    ),
  },
];
