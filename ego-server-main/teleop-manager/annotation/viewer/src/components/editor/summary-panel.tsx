import { DollarSign, BarChart3, Cpu } from "lucide-react";
import type { PipelineSummary } from "@/lib/types";

export function SummaryPanel({ summary }: { summary: PipelineSummary | null }) {
  if (!summary) return null;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-center gap-2">
        <BarChart3 className="size-3.5 text-muted-foreground" />
        <h3 className="text-[12px] font-medium text-muted-foreground uppercase tracking-wider">
          Pipeline Summary
        </h3>
      </div>

      <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 text-[12px]">
        {summary.overall_agreement != null && (
          <>
            <span className="text-muted-foreground">Agreement</span>
            <span className="font-mono tabular-nums">
              {(summary.overall_agreement * 100).toFixed(1)}%
            </span>
          </>
        )}

        {summary.segments_final != null && (
          <>
            <span className="text-muted-foreground">Segments</span>
            <span className="font-mono tabular-nums">{summary.segments_final}</span>
          </>
        )}

        {summary.elapsed_seconds != null && (
          <>
            <span className="text-muted-foreground">Duration</span>
            <span className="font-mono tabular-nums">
              {summary.elapsed_seconds.toFixed(1)}s
            </span>
          </>
        )}
      </div>

      {summary.adapter_cost_usd != null && summary.adapter_cost_usd > 0 && (
        <div className="flex items-center gap-2 text-[12px]">
          <DollarSign className="size-3 text-muted-foreground" />
          <span className="text-muted-foreground">Cost:</span>
          <span className="font-mono tabular-nums">
            ${summary.adapter_cost_usd.toFixed(4)}
          </span>
        </div>
      )}

      {summary.adapters_used?.length > 0 && (
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2 text-[12px]">
            <Cpu className="size-3 text-muted-foreground" />
            <span className="text-muted-foreground">Adapters</span>
          </div>
          <div className="flex flex-wrap gap-1 pl-5">
            {summary.adapters_used.map((adapter) => (
              <span
                key={adapter}
                className="rounded-md bg-muted px-2 py-0.5 text-[11px] text-muted-foreground"
              >
                {adapter}
              </span>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
