export default function Loading() {
  return (
    <div className="p-6 md:p-8 animate-pulse">
      <div className="h-7 w-40 bg-muted rounded mb-1" />
      <div className="h-4 w-24 bg-muted rounded mb-6" />
      <div className="bg-card border border-border rounded-xl overflow-hidden">
        <div className="px-5 py-3 space-y-3">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-10 w-full bg-muted rounded" />
          ))}
        </div>
      </div>
    </div>
  );
}
