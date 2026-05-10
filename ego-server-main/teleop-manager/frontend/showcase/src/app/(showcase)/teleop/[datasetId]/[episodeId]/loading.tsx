export default function Loading() {
  return (
    <div className="p-4 md:p-6 lg:p-8 max-w-7xl mx-auto animate-pulse">
      <div className="h-4 w-48 bg-muted rounded mb-4" />
      <div className="flex items-center justify-between mb-6">
        <div className="h-4 w-20 bg-muted rounded" />
        <div className="h-4 w-20 bg-muted rounded" />
      </div>
      <div className="flex flex-col md:flex-row gap-6">
        <div className="md:flex-1">
          <div className="aspect-video bg-muted rounded-lg" />
        </div>
        <aside className="md:w-64 flex-shrink-0">
          <div className="bg-card border border-border rounded-xl p-5 space-y-4">
            {[1, 2, 3, 4].map((i) => (
              <div key={i}>
                <div className="h-3 w-16 bg-muted rounded mb-1" />
                <div className="h-4 w-28 bg-muted rounded" />
              </div>
            ))}
          </div>
        </aside>
      </div>
    </div>
  );
}
