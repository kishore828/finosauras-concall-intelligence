"use client";

import Link from "next/link";
import { useState } from "react";
import { EmptyState, ErrorBanner, SectionTitle, TableSkeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { Company } from "@/lib/types";

export default function CompaniesPage() {
  const [search, setSearch] = useState("");
  const { data, error, isLoading } = useApi<{ page: { total: number }; items: Company[] }>(
    `/api/v1/companies?search=${encodeURIComponent(search)}&limit=100`,
  );

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-mist-200">Companies</h1>
        <p className="mt-1 text-sm text-mist-400">
          Watchlist companies tracked on both NSE and BSE.
        </p>
      </div>

      <input
        type="search"
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder="Search by name…"
        className="w-full max-w-md rounded-lg border border-ink-600 bg-ink-850 px-4 py-2.5 text-sm text-mist-200 placeholder:text-mist-400 focus:border-accent-600 focus:outline-none"
      />

      {error ? (
        <ErrorBanner error={error} />
      ) : isLoading ? (
        <TableSkeleton rows={6} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title={search ? `No companies match “${search}”` : "No companies yet"}
          hint="Companies are created automatically from config/watchlist.yaml when the poller runs."
        />
      ) : (
        <section>
          <SectionTitle title={`${data.page.total} companies`} />
          <div className="card divide-y divide-ink-700/60">
            {data.items.map((company) => (
              <Link
                key={company.id}
                href={`/companies/${company.id}`}
                className="flex flex-wrap items-center gap-3 px-4 py-3.5 transition-colors hover:bg-ink-800"
              >
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-mist-200">
                    {company.name}
                  </div>
                  <div className="text-xs text-mist-400">
                    {company.sector ?? "sector n/a"}
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2 font-mono text-xs">
                  {company.nse_symbol ? (
                    <span className="rounded bg-ink-700 px-2 py-0.5 text-mist-200">
                      NSE {company.nse_symbol}
                    </span>
                  ) : null}
                  {company.bse_code ? (
                    <span className="rounded bg-ink-700 px-2 py-0.5 text-mist-200">
                      BSE {company.bse_code}
                    </span>
                  ) : null}
                </div>
                <span className="tabular text-xs text-mist-400">
                  {company.filings_count} filing{company.filings_count === 1 ? "" : "s"}
                </span>
              </Link>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
