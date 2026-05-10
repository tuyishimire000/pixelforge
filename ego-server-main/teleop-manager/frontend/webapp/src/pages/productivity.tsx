import { useBreadcrumb } from "@/hooks/use-breadcrumb";
import { ProductivityTab } from "@/components/schedules/productivity-tab";

export function ProductivityPage() {
  useBreadcrumb([{ label: "Productivity" }]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-serif text-[28px]">Productivity</h1>
        <p className="text-[13px] text-muted-foreground mt-1.5">
          Track operator throughput, episode trends, and quality metrics
        </p>
      </div>
      <ProductivityTab />
    </div>
  );
}
