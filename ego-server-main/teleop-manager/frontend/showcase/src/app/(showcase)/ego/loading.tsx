export default function Loading() {
  return (
    <div className="p-6 md:p-8 animate-pulse">
      <div className="h-4 w-32 bg-muted rounded mb-6" />
      <div className="h-7 w-48 bg-muted rounded mb-1" />
      <div className="h-4 w-64 bg-muted rounded mb-8" />
      <div className="flex flex-col gap-6">
        {[1, 2, 3].map((i) => (
          <div
            key={i}
            className="bg-card border border-border rounded-xl overflow-hidden"
          >
            <div className="px-5 py-3 border-b border-separator">
              <div className="h-4 w-28 bg-muted rounded" />
            </div>
            <div className="px-5 py-3 space-y-3">
              <div className="h-4 w-full bg-muted rounded" />
              <div className="h-4 w-3/4 bg-muted rounded" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
