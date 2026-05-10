import { useState } from "react";
import { ArrowUpDown } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Skeleton } from "@/components/ui/skeleton";
import { CHART_PALETTE } from "@/lib/chart-utils";
import { cn } from "@/lib/utils";
import type { OperatorProductivity } from "@/lib/types";
import type { Metric } from "@/components/schedules/productivity-tab";

interface Props {
  operators: OperatorProductivity[];
  metric: Metric;
  isLoading: boolean;
}

type SortKey = "episode_count" | "total_duration_secs" | "avg_duration_secs" | "qc_pass_rate";

function formatDuration(secs: number): string {
  const hours = Math.floor(secs / 3600);
  const mins = Math.floor((secs % 3600) / 60);
  if (hours > 0) return `${hours}h ${mins}m`;
  return `${mins}m`;
}

function formatAvgDuration(secs: number): string {
  if (secs < 60) return `${secs.toFixed(1)}s`;
  const mins = Math.floor(secs / 60);
  const remainder = Math.round(secs % 60);
  return `${mins}m ${remainder}s`;
}

function passRateColor(rate: number | null): string {
  if (rate === null) return "text-muted-foreground";
  if (rate >= 0.8) return "text-emerald-500";
  if (rate >= 0.6) return "text-amber-500";
  return "text-red-500";
}

export function OperatorThroughputTable({ operators, metric, isLoading }: Props) {
  const isHours = metric === "hours";
  const defaultSort: SortKey = isHours ? "total_duration_secs" : "episode_count";
  const [sortKey, setSortKey] = useState<SortKey>(defaultSort);
  const [sortAsc, setSortAsc] = useState(false);

  if (isLoading) return <Skeleton className="h-[200px]" />;

  if (operators.length === 0) {
    return (
      <div className="rounded-lg border border-border/60 p-6">
        <h3 className="text-[13px] font-medium mb-4">Operator Summary</h3>
        <p className="text-[12px] text-muted-foreground text-center py-8">No operator data in this range</p>
      </div>
    );
  }

  function handleSort(key: SortKey) {
    if (sortKey === key) {
      setSortAsc(!sortAsc);
    } else {
      setSortKey(key);
      setSortAsc(false);
    }
  }

  const sorted = [...operators].sort((a, b) => {
    const aVal = a[sortKey] ?? -1;
    const bVal = b[sortKey] ?? -1;
    return sortAsc ? aVal - bVal : bVal - aVal;
  });

  function SortableHeader({ label, field }: { label: string; field: SortKey }) {
    return (
      <TableHead
        className="cursor-pointer select-none text-right"
        onClick={() => handleSort(field)}
      >
        <span className="inline-flex items-center gap-1">
          {label}
          <ArrowUpDown className={cn("size-3", sortKey === field ? "opacity-100" : "opacity-30")} />
        </span>
      </TableHead>
    );
  }

  return (
    <div className="rounded-lg border border-border/60 p-6">
      <h3 className="text-[13px] font-medium mb-4">Operator Summary</h3>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Operator</TableHead>
            {isHours ? (
              <SortableHeader label="Recording Hours" field="total_duration_secs" />
            ) : (
              <SortableHeader label="Episodes" field="episode_count" />
            )}
            {isHours ? (
              <SortableHeader label="Episodes" field="episode_count" />
            ) : (
              <SortableHeader label="Total Hours" field="total_duration_secs" />
            )}
            <SortableHeader label="Avg Duration" field="avg_duration_secs" />
            <SortableHeader label="QC Pass Rate" field="qc_pass_rate" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {sorted.map((op, i) => (
            <TableRow key={op.operator_id}>
              <TableCell>
                <span className="inline-flex items-center gap-2">
                  <span
                    className="inline-block size-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: CHART_PALETTE[i % CHART_PALETTE.length] }}
                  />
                  <span className="text-[13px]">{op.operator_name ?? op.operator_id.slice(0, 8)}</span>
                </span>
              </TableCell>
              {isHours ? (
                <>
                  <TableCell className="text-right tabular-nums font-mono text-[13px]">
                    {formatDuration(op.total_duration_secs)}
                  </TableCell>
                  <TableCell className="text-right tabular-nums font-mono text-[13px] text-muted-foreground">
                    {op.episode_count}
                  </TableCell>
                </>
              ) : (
                <>
                  <TableCell className="text-right tabular-nums font-mono text-[13px]">
                    {op.episode_count}
                  </TableCell>
                  <TableCell className="text-right tabular-nums font-mono text-[13px] text-muted-foreground">
                    {formatDuration(op.total_duration_secs)}
                  </TableCell>
                </>
              )}
              <TableCell className="text-right tabular-nums font-mono text-[13px]">
                {formatAvgDuration(op.avg_duration_secs)}
              </TableCell>
              <TableCell className={cn("text-right tabular-nums font-mono text-[13px]", passRateColor(op.qc_pass_rate))}>
                {op.qc_pass_rate !== null
                  ? `${(op.qc_pass_rate * 100).toFixed(0)}%`
                  : "—"}
                {op.qc_pass_rate !== null && (
                  <span className="text-[10px] text-muted-foreground ml-1">
                    ({op.qc_approved}/{op.qc_approved + op.qc_rejected})
                  </span>
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
