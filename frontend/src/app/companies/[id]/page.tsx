"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { QuarterTag, StatusBadge } from "@/components/badges";
import {
  CardSkeleton,
  EmptyState,
  ErrorBanner,
  SectionTitle,
  TableSkeleton,
} from "@/components/ui";
import { useApi } from "@/lib/api";
import type { Company, Filing } from "@/lib/types";

export default function CompanyDetailPage() {
  const params = useParams<{ id: string }>();
  const company = useApi<Company>(`/api/v1/companies/${params.id}`);
  const filings = useApi<{ page: { total: number }; items: Filing[] }>(
    `/api/v1/filings?company_id=${params.id}&limit=50`,
  );

  if (company.error) {
    return <ErrorBanner error={company.error} />;
  }
  if (!company.data) {
    return <CardSkeleton lines={4} />;
  }

  const c = company.data;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-mist-200">{c.name}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-mist-400">
            <span>{c.sector ?? "sector n/a"}</span>
            {c.nse_symbol ? (
              <span className="rounded bg-ink-700 px-2 py-0.5 font-mono text-mist-200">
                NSE {c.nse_symbol}
              </span>
            ) : null}
            {c.bse_code ? (
              <span className="rounded bg-ink-700 px-2 py-0.5 font-mono text-mist-200">
                BSE {c.bse_code}
              </span>
            ) : null}
          </div>
        </div>
        <Link className="text-sm text-accent-400" href="/companies">
          ← all companies
        </Link>
      </div>

      <section>
        <SectionTitle title={`Filings (${filings.data?.page.total ?? 0})`} />
        {filings.error ? (
          <ErrorBanner error={filings.error} />
        ) : !filings.data ? (
          <TableSkeleton rows={4} />
        ) : filings.data.items.length === 0 ? (
          <EmptyState
            title="No filings for this company yet"
            hint="They appear here as soon as an exchange announcement is classified as an earnings-call transcript."
          />
        ) : (
          <div className="card divide-y divide-ink-700/60">
            {filings.data.items.map((filing) => (
              <Link
                key={filing.id}
                href={`/filings/${filing.id}`}
                className="flex flex-wrap items-center gap-3 px-4 py-3 transition-colors hover:bg-ink-800"
              >
                <StatusBadge state={filing.state} />
                <span className="min-w-0 flex-1 truncate text-sm text-mist-200">
                  {filing.quarter ?? "quarter unknown"} earnings call
                </span>
                <QuarterTag quarter={filing.quarter} />
                <span className="text-xs text-mist-400">{filing.source}</span>
                {filing.has_summary ? (
                  <span className="rounded-full bg-accent-600/15 px-2 py-0.5 text-xs text-accent-400">
                    summary
                  </span>
                ) : null}
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
