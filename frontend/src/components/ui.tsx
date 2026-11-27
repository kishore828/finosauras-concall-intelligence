"use client";

export function StatCard({
  label,
  value,
  sub,
  accent,
}: {
  label: string;
  value: string | number;
  sub?: string;
  accent?: boolean;
}) {
  return (
    <div className="card p-4">
      <div className="text-[11px] font-medium uppercase tracking-wider text-mist-400">
        {label}
      </div>
      <div
        className={`tabular mt-1.5 text-2xl font-semibold ${
          accent ? "text-accent-400" : "text-mist-200"
        }`}
      >
        {value}
      </div>
      {sub ? <div className="mt-1 text-xs text-mist-400">{sub}</div> : null}
    </div>
  );
}

export function Skeleton({ className = "h-4" }: { className?: string }) {
  return <div className={`shimmer rounded ${className}`} aria-hidden />;
}

export function CardSkeleton({ lines = 3 }: { lines?: number }) {
  return (
    <div className="card space-y-3 p-4">
      {Array.from({ length: lines }).map((_, index) => (
        <Skeleton
          key={index}
          className={`h-4 ${index % 2 ? "w-4/5" : "w-full"}`}
        />
      ))}
    </div>
  );
}

export function TableSkeleton({ rows = 5 }: { rows?: number }) {
  return (
    <div className="card divide-y divide-ink-700">
      {Array.from({ length: rows }).map((_, index) => (
        <div key={index} className="flex items-center gap-4 p-3.5">
          <Skeleton className="h-3 w-8" />
          <Skeleton className="h-3 flex-1" />
          <Skeleton className="h-3 w-24" />
        </div>
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  hint,
}: {
  title: string;
  hint?: string;
}) {
  return (
    <div className="card flex flex-col items-center gap-2 px-6 py-12 text-center">
      <div className="text-2xl opacity-40" aria-hidden>
        ⌀
      </div>
      <div className="text-sm font-medium text-mist-300">{title}</div>
      {hint ? <div className="max-w-md text-xs text-mist-400">{hint}</div> : null}
    </div>
  );
}

export function ErrorBanner({ error }: { error: Error }) {
  return (
    <div
      role="alert"
      className="rounded-lg border border-red-500/40 bg-red-500/10 px-4 py-3 text-sm text-red-200"
    >
      <span className="font-semibold">Something went wrong: </span>
      {error.message}
      <div className="mt-1 text-xs text-red-300/80">
        Check that the API is running and reachable at /api/v1.
      </div>
    </div>
  );
}

export function SectionTitle({
  title,
  right,
}: {
  title: string;
  right?: React.ReactNode;
}) {
  return (
    <div className="mb-3 flex items-center justify-between">
      <h2 className="text-sm font-semibold uppercase tracking-wider text-mist-400">
        {title}
      </h2>
      {right}
    </div>
  );
}
