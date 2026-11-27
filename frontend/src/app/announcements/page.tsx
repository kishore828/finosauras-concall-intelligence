"use client";

import { EmptyState, ErrorBanner, TableSkeleton } from "@/components/ui";
import { useApi } from "@/lib/api";
import type { Announcement } from "@/lib/types";

function timeOf(value: string | null) {
  return value ? value.slice(0, 19).replace("T", " ") : "—";
}

export default function AnnouncementsPage() {
  const { data, error, isLoading } = useApi<{
    page: { total: number };
    items: Announcement[];
  }>("/api/v1/announcements?limit=80");

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold text-mist-200">
          Transcript announcements
        </h1>
        <p className="mt-1 text-sm text-mist-400">
          Exchange announcements classified as earnings-call transcripts (latest
          first).
        </p>
      </div>

      {error ? (
        <ErrorBanner error={error} />
      ) : isLoading ? (
        <TableSkeleton rows={8} />
      ) : !data || data.items.length === 0 ? (
        <EmptyState
          title="No transcript announcements yet"
          hint="Run a poll — classified announcements land here with their source document link."
        />
      ) : (
        <div className="card divide-y divide-ink-700/60">
          {data.items.map((announcement) => (
            <div key={announcement.id} className="px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[11px] text-mist-200">
                  {announcement.exchange}
                </span>
                {announcement.quarter_hint ? (
                  <span className="rounded bg-accent-600/15 px-1.5 py-0.5 font-mono text-[11px] text-accent-400">
                    {announcement.quarter_hint}
                  </span>
                ) : null}
                {announcement.is_audio_only ? (
                  <span className="rounded bg-amber-500/10 px-1.5 py-0.5 text-[11px] text-amber-300">
                    audio-only
                  </span>
                ) : null}
                <span className="tabular ml-auto text-xs text-mist-400">
                  {timeOf(announcement.posted_at)}
                </span>
              </div>
              <div className="mt-1.5 text-sm text-mist-300">
                {announcement.headline}
              </div>
              {announcement.subcategory ? (
                <div className="mt-0.5 text-xs text-mist-400">
                  {announcement.subcategory}
                </div>
              ) : null}
              {announcement.attachment_url ? (
                <a
                  className="mt-1 inline-block break-all text-xs text-accent-400 hover:underline"
                  href={announcement.attachment_url}
                  target="_blank"
                  rel="noreferrer noopener"
                >
                  source document ↗
                </a>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
