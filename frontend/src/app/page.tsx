"use client";

import Link from "next/link";
import { LiveFeed } from "@/components/LiveFeed";
import { QuarterTag, StatusBadge } from "@/components/badges";
import {
  CardSkeleton,
  EmptyState,
  ErrorBanner,
  SectionTitle,
  StatCard,
  TableSkeleton,
} from "@/components/ui";
import { api, triggerPoll, useApi } from "@/lib/api";
import type { Filing, Stats, SummaryMeta } from "@/lib/types";
import { useState } from "react";

const PIPELINE_STAGES = [
  "discovered",
  "queued",
  "downloading",
  "extracting",
  "summarizing",
  "summarized",
];

export default function DashboardPage() {
  const stats = useApi<Stats>("/api/v1/stats");
  const filings = useApi<{ page: { total: number }; items: Filing[] }>(
    "/api/v1/filings?limit=8",
  );
  const summaries = useApi<{ page: { total: number }; items: SummaryMeta[] }>(
    "/api/v1/summaries?latest_only=true&limit=5",
  );
  const [pollMessage, setPollMessage] = useState<string | null>(null);
  const [polling, setPolling] = useState(false);

  const inFlight = PIPELINE_STAGES.filter(
    (stage) => (stats.data?.filings_by_state[stage] ?? 0) > 0,
  );

  async function onTriggerPoll() {
    setPolling(true);
    setPollMessage(null);
    try {
      const result = await triggerPoll();
      setPollMessage(
        `Poll complete: ${result.announcements_seen} announcements seen, ${result.filings_created} new filings created.`,
      );
      await Promise.all([
        stats.mutate(),
        filings.mutate(),
        summaries.mutate(),
      ]);
    } catch (error) {
      setPollMessage(
        `Poll failed: ${error instanceof Error ? error.message : "unknown error"}`,
      );
    } finally {
      setPolling(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-mist-200">
            Pipeline dashboard
          </h1>
          <p className="mt-1 text-sm text-mist-400">
            Live view of exchange ingestion, transcript processing and AI
            summaries.
          </p>
        </div>
        <button
          type="button"
          onClick={onTriggerPoll}
          disabled={polling}
          className="rounded-lg bg-accent-600 px-4 py-2 text-sm font-medium text-ink-950 transition-colors hover:bg-accent-500 disabled:opacity-50"
        >
          {polling ? "Polling exchanges…" : "Poll exchanges now"}
        </button>
      </div>

      {pollMessage ? (
        <div className="rounded-lg border border-ink-600 bg-ink-850 px-4 py-2.5 text-sm text-mist-300">
          {pollMessage}
        </div>
      ) : null}

      {stats.error ? (
        <ErrorBanner error={stats.error} />
      ) : !stats.data ? (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {Array.from({ length: 4 }).map((_, index) => (
            <CardSkeleton key={index} />
          ))}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatCard
              label="Companies tracked"
              value={stats.data.companies}
              sub="from watchlist.yaml"
            />
            <StatCard
              label="Filings processed"
              value={stats.data.filings_total}
              sub={`${inFlight.length ? `${inFlight.length} stage(s) in flight` : "pipeline idle"}`}
            />
            <StatCard
              label="AI summaries"
              value={stats.data.summaries_total}
              accent
              sub="grounded & validated"
            />
            <StatCard
              label="Raw announcements"
              value={stats.data.announcements_total}
              sub={`${stats.data.transcripts_total} transcript-classified`}
            />
          </div>

          <div className="card flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 text-xs text-mist-400">
            <span>
              <span className="text-mist-300">Exchange monitoring:</span>{" "}
              {stats.data.last_poll
                ? `${stats.data.last_poll.status} (${stats.data.last_poll.mode}) · ${stats.data.last_poll.announcements_seen} seen · ${stats.data.last_poll.filings_created} created`
                : "no exchange poll run yet"}
            </span>
            <span>
              <span className="text-mist-300">Worker heartbeat:</span>{" "}
              {stats.data.worker_heartbeat
                ? stats.data.worker_heartbeat
                : "no heartbeat yet"}
            </span>
            {inFlight.length ? (
              <span className="flex items-center gap-1.5 text-sky-300">
                <span className="pulse-dot h-2 w-2 rounded-full bg-sky-400" />
                in flight: {inFlight.join(", ")}
              </span>
            ) : null}
          </div>
        </>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <LiveFeed compact />
        <section>
          <SectionTitle
            title="Latest summaries"
            right={
              <Link className="text-xs text-accent-400" href="/filings">
                all filings →
              </Link>
            }
          />
          {summaries.error ? (
            <ErrorBanner error={summaries.error} />
          ) : !summaries.data ? (
            <TableSkeleton rows={4} />
          ) : summaries.data.items.length === 0 ? (
            <EmptyState
              title="No summaries yet"
              hint="Summaries appear here as soon as the pipeline finishes grounding and validation."
            />
          ) : (
            <div className="card divide-y divide-ink-700/60">
              {summaries.data.items.map((summary) => (
                <Link
                  key={summary.id}
                  href={`/filings/${summary.filing_id}`}
                  className="block px-4 py-3 transition-colors hover:bg-ink-800"
                >
                  <div className="flex items-center justify-between gap-3">
                    <span className="truncate text-sm text-mist-200">
                      {summary.tldr?.[0]?.point ?? "Summary ready"}
                    </span>
                    <QuarterTag quarter={summary.quarter} />
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-mist-400">
                    <span>
                      {summary.provider}/{summary.model} ·{" "}
                      {summary.sentiment?.overall ?? "tone n/a"}
                    </span>
                    {summary.provider?.startsWith("sample-import:") ? (
                      <span className="rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[10px] text-mist-300">
                        imported sample
                      </span>
                    ) : null}
                  </div>
                </Link>
              ))}
            </div>
          )}
        </section>
      </div>

      <section>
        <SectionTitle title="Recent filings" />
        {filings.error ? (
          <ErrorBanner error={filings.error} />
        ) : !filings.data ? (
          <TableSkeleton />
        ) : filings.data.items.length === 0 ? (
          <EmptyState
            title="No filings yet"
            hint="Trigger a poll or run the CLI to ingest transcripts."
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
                  {filing.company_name ?? `company #${filing.company_id}`}
                </span>
                <QuarterTag quarter={filing.quarter} />
                <span className="text-xs text-mist-400">{filing.source}</span>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
