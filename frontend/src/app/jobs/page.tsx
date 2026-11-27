"use client";

import Link from "next/link";
import { EmptyState, ErrorBanner, TableSkeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { Job } from "@/lib/types";

const JOB_STATUS_STYLES: Record<string, string> = {
  success: "bg-accent-600/15 text-accent-400 border-accent-600/40",
  started: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  queued: "bg-ink-700 text-mist-300 border-ink-600",
  retry: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  failure: "bg-red-500/10 text-red-300 border-red-500/30",
};

export default function JobsPage() {
  const { data, error, isLoading } = useApi<{
    page: { total: number };
    items: Job[];
  }>("/api/v1/jobs?limit=60");

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-mist-200">Background jobs</h1>
        <p className="mt-1 text-sm text-mist-400">
          Celery task executions with retry history (durable jobs table).
        </p>
      </div>

      {error ? (
        <ErrorBanner error={error} />
      ) : isLoading ? (
        <TableSkeleton rows={8} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="No job executions recorded yet"
          hint="Jobs appear once the worker processes filings."
        />
      ) : (
        <div className="card divide-y divide-ink-700/60">
          {data.items.map((job) => (
            <div key={job.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
              <span
                className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
                  JOB_STATUS_STYLES[job.status] ?? "border-ink-600 text-mist-300"
                }`}
              >
                {job.status}
              </span>
              <span className="font-mono text-xs text-mist-300">{job.kind}</span>
              {job.filing_id ? (
                <Link
                  className="text-xs text-accent-400 hover:underline"
                  href={`/filings/${job.filing_id}`}
                >
                  filing #{job.filing_id}
                </Link>
              ) : null}
              <span className="tabular ml-auto text-xs text-mist-400">
                attempt {job.attempts} · {job.finished_at?.slice(11, 19) ?? "—"}
              </span>
              {job.last_error ? (
                <div className="w-full truncate text-xs text-red-300/80">
                  {job.last_error}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
