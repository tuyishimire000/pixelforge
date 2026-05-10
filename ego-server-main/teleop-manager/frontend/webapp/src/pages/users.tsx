import { useState, useMemo } from "react";
import type { RowSelectionState } from "@tanstack/react-table";
import { Plus, ListChecks } from "lucide-react";
import { DataTable } from "@/components/data-table/data-table";
import { createSelectColumn } from "@/components/data-table/select-column";
import { userColumns } from "@/components/users/user-columns";
import { UserDetailPanel } from "@/components/users/user-detail-panel";
import { UserCreateDialog } from "@/components/users/user-create-dialog";
import { UserBatchToolbar } from "@/components/users/user-batch-toolbar";
import { useUsers } from "@/lib/api/users";
import { SegmentedControl, SegmentedControlItem } from "@/components/ui/segmented-control";
import { Button } from "@/components/ui/button";

import type { User } from "@/lib/types";

type FilterKey = "all" | "pending" | "operator" | "manager" | "admin";

const FILTERS: { key: FilterKey; label: string }[] = [
  { key: "all", label: "All" },
  { key: "pending", label: "Pending Approval" },
  { key: "operator", label: "Operators" },
  { key: "manager", label: "Managers" },
  { key: "admin", label: "Admins" },
];

export function UsersPage() {
  const { data: users, isLoading } = useUsers();
  const [filter, setFilter] = useState<FilterKey>("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [panelOpen, setPanelOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [batchMode, setBatchMode] = useState(false);
  const [rowSelection, setRowSelection] = useState<RowSelectionState>({});

  const pendingCount = useMemo(
    () => users?.filter((u) => u.approval_status === "pending").length ?? 0,
    [users]
  );

  const filtered = useMemo(() => {
    if (!users) return [];
    switch (filter) {
      case "pending":
        return users.filter((u) => u.approval_status === "pending");
      case "operator":
        return users.filter((u) => u.role === "operator");
      case "manager":
        return users.filter((u) => u.role === "manager");
      case "admin":
        return users.filter((u) => u.role === "admin");
      default:
        return users;
    }
  }, [users, filter]);

  const showBatchOption = filter === "pending";

  const columns = useMemo(() => {
    return batchMode && showBatchOption
      ? [createSelectColumn<User>(), ...userColumns]
      : userColumns;
  }, [batchMode, showBatchOption]);

  const selectedItems = useMemo(() => {
    return Object.keys(rowSelection)
      .filter((key) => rowSelection[key])
      .map((key) => filtered[Number(key)])
      .filter(Boolean) as User[];
  }, [rowSelection, filtered]);

  function handleRowClick(user: User) {
    if (batchMode && showBatchOption) return;
    setSelectedId(user.id);
    setPanelOpen(true);
  }

  function handleToggleBatch() {
    setBatchMode((prev) => {
      if (prev) setRowSelection({});
      return !prev;
    });
  }

  function handleBatchComplete() {
    setRowSelection({});
  }

  return (
    <div className="space-y-6">
      {/* Page header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-serif font-bold">Users</h1>
          <p className="text-muted-foreground mt-1">
            Manage operators, approve registrations, and monitor activity.
          </p>
        </div>
        <div className="flex items-center gap-2">
          {showBatchOption && (
            <Button
              variant={batchMode ? "highlight" : "outline"}
              size="sm"
              onClick={handleToggleBatch}
            >
              <ListChecks className="size-4" />
              {batchMode ? "Exit Batch" : "Batch Mode"}
            </Button>
          )}
          <Button variant="highlight" onClick={() => setCreateOpen(true)}>
            <Plus className="size-4" />
            Create User
          </Button>
        </div>
      </div>

      {/* Filter tabs */}
      <SegmentedControl
        value={filter}
        onValueChange={(v) => {
          setFilter(v as FilterKey);
          if (v !== "pending") {
            setBatchMode(false);
            setRowSelection({});
          }
        }}
      >
        {FILTERS.map(({ key, label }) => (
          <SegmentedControlItem key={key} value={key}>
            {label}
            {key === "pending" && pendingCount > 0 && (
              <span className="ml-1.5 inline-flex items-center justify-center rounded-full bg-amber-500 text-white text-[10px] font-bold min-w-[18px] h-[18px] px-1">
                {pendingCount}
              </span>
            )}
            {key !== "all" && key !== "pending" && users && (
              <span className="ml-1.5 text-xs opacity-60">
                {users.filter((u: User) => u.role === key).length}
              </span>
            )}
          </SegmentedControlItem>
        ))}
      </SegmentedControl>

      {/* Batch Toolbar */}
      {batchMode && showBatchOption && selectedItems.length > 0 && (
        <UserBatchToolbar
          selectedItems={selectedItems}
          onComplete={handleBatchComplete}
        />
      )}

      {/* Data table */}
      <DataTable
        columns={columns}
        data={filtered}
        isLoading={isLoading}
        onRowClick={handleRowClick}
        filterColumn="display_name"
        filterPlaceholder="Search users..."
        enableRowSelection={batchMode && showBatchOption}
        rowSelection={rowSelection}
        onRowSelectionChange={setRowSelection}
      />

      {/* Detail panel */}
      <UserDetailPanel
        userId={selectedId}
        open={panelOpen}
        onOpenChange={setPanelOpen}
      />

      {/* Create dialog */}
      <UserCreateDialog open={createOpen} onOpenChange={setCreateOpen} />
    </div>
  );
}
