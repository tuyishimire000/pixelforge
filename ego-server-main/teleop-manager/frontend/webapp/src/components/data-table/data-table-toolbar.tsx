import type { Table } from "@tanstack/react-table";
import { Search } from "lucide-react";
import { Input } from "@/components/ui/input";

interface DataTableToolbarProps<TData> {
  table: Table<TData>;
  filterColumn?: string;
  filterPlaceholder?: string;
  actions?: React.ReactNode;
}

export function DataTableToolbar<TData>({
  table,
  filterColumn,
  filterPlaceholder = "Search...",
  actions,
}: DataTableToolbarProps<TData>) {
  const column = filterColumn ? table.getColumn(filterColumn) : undefined;

  if (!column) return null;

  const filterValue = (column.getFilterValue() as string) ?? "";

  return (
    <div className="flex items-center gap-2 pb-4">
      <div className="relative max-w-sm flex-1">
        <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
        <Input
          placeholder={filterPlaceholder}
          value={filterValue}
          onChange={(e) => column.setFilterValue(e.target.value)}
          className="pl-9"
        />
      </div>
      {actions}
    </div>
  );
}
