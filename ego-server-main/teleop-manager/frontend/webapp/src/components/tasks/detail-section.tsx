// Labeled section used inside task detail cards.

export function DetailSection({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <h3 className="text-[10px] uppercase tracking-[0.12em] font-semibold text-muted-foreground">
        {label}
      </h3>
      <div>{children}</div>
    </div>
  );
}
