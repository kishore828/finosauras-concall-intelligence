"use client";

import Link from "next/link";
import { useState } from "react";
import { QuarterTag, StatusBadge } from "@/components/badges";
import { EmptyState, ErrorBanner, TableSkeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import { FILING_STATES, type Filing } from "@/lib/types";

export default function FilingsPage() {
  const [state, setState] = useState("");
  const { data, error, isLoading } = useApi<{
    page: { total: number };
    items: Filing[];
  }>(`/api/v1/filings?limit=60${state ? `&state=${state}` : ""}`);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-mist-200">Filings</h1>
          <p className="mt-1 text-sm text-mist-400">
            Every transcript moving through the pipeline.
          </p>
        </div>
        <select
          value={state}
          onChange={(event) => setState(event.target.value)}
          className="rounded-lg border border-ink-600 bg-ink-850 px-3 py-2 text-sm text-mist-200 focus:border-accent-600 focus:outline-none"
          aria-label="Filter by state"
        >
          <option value="">All states</option>
          {FILING_STATES.map((option) => (
            <option key={option} value={option}>
              {option.replaceAll("_", " ")}
            </option>
          ))}
        </select>
      </div>

      {error ? (
        <ErrorBanner error={error} />
      ) : isLoading ? (
        <TableSkeleton rows={8} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="No filings match"
          hint="Trigger a poll from the dashboard or ingest a URL with the CLI."
        />
      ) : (
        <div className="card divide-y divide-ink-700/60">
          {data.items.map((filing) => (
            <Link
              key={filing.id}
              href={`/filings/${filing.id}`}
              className="flex flex-wrap items-center gap-3 px-4 py-3 transition-colors hover:bg-ink-800"
            >
              <span className="tabular w-10 font-mono text-xs text-mist-400">
                #{filing.id}
              </span>
              <StatusBadge state={filing.state} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-mist-200">
                  {filing.company_name ?? `company #${filing.company_id}`}
                </div>
                {filing.failure_reason ? (
                  <div className="truncate text-xs text-red-300/80">
                    {filing.failure_reason}
                  </div>
                ) : null}
              </div>
              <QuarterTag quarter={filing.quarter} />
              <span className="w-16 text-right text-xs text-mist-400">
                {filing.source}
              </span>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}
