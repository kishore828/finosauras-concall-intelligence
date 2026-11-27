"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import { QuarterTag, StatusBadge } from "@/components/badges";
import { SummaryViewer } from "@/components/SummaryViewer";
import {
  CardSkeleton,
  EmptyState,
  ErrorBanner,
} from "@/components/ui";
import { api, useApi } from "@/lib/api";
import type { Filing, SummaryPayload } from "@/lib/types";

const TABS = ["summary", "metrics", "guidance", "risks", "qa", "transcript", "source"] as const;
type Tab = (typeof TABS)[number];

function TranscriptPane({ filingId }: { filingId: string }) {
  const { data, error, isLoading } = useSWR(
    `/api/v1/filings/${filingId}/transcript.txt`,
    (url: string) => fetch(url).then((r) => (r.ok ? r.text() : null)),
    { revalidateOnFocus: false },
  );
  if (error) {
    return <div className="card p-6 text-sm text-mist-400">Transcript not extracted yet.</div>;
  }
  if (isLoading) {
    return <CardSkeleton lines={6} />;
  }
  if (!data) {
    return <EmptyState title="Transcript not extracted yet" />;
  }
  return (
    <pre className="card max-h-[70vh] overflow-auto whitespace-pre-wrap p-5 text-sm leading-relaxed text-mist-300">
      {data}
    </pre>
  );
}

export default function FilingDetailPage() {
  const params = useParams<{ id: string }>();
  const filingId = params.id;
  const filing = useApi<Filing>(`/api/v1/filings/${filingId}`);
  const [tab, setTab] = useState<Tab>("summary");

  const summary = useApi<{ id: number; payload: SummaryPayload }>(
    filing.data?.has_summary && filing.data?.latest_summary_id
      ? `/api/v1/summaries/${filing.data.latest_summary_id}`
      : null,
  );

  if (filing.error) {
    return <ErrorBanner error={filing.error} />;
  }
  if (!filing.data) {
    return <CardSkeleton lines={6} />;
  }

  const f = filing.data;
  const payload = summary.data?.payload;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-xl font-semibold text-mist-200">
              {f.company_name ?? `company #${f.company_id}`}
            </h1>
            <QuarterTag quarter={f.quarter} />
            <StatusBadge state={f.state} />
          </div>
          <div className="mt-1 text-xs text-mist-400">
            filing #{f.id} · source: {f.source} · discovered{" "}
            {f.discovered_at?.slice(0, 19).replace("T", " ") ?? "—"}
            {f.transcript
              ? ` · ${f.transcript.n_pages} pages · ${f.transcript.speaker_count} speakers · ${f.transcript.extraction_mode}`
              : ""}
          </div>
          {f.failure_reason ? (
            <div className="mt-2 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-200">
              {f.failure_reason}
            </div>
          ) : null}
        </div>
        <Link className="text-sm text-accent-400" href="/filings">
          ← all filings
        </Link>
      </div>

      <div className="flex gap-1.5 overflow-x-auto pb-1">
        {TABS.map((option) => {
          const disabled =
            (option === "summary" ||
              option === "metrics" ||
              option === "guidance" ||
              option === "risks" ||
              option === "qa") &&
            !f.has_summary;
          return (
            <button
              key={option}
              type="button"
              disabled={disabled}
              onClick={() => setTab(option)}
              className={`rounded-lg px-3 py-1.5 text-sm transition-colors ${
                tab === option
                  ? "bg-accent-600 font-medium text-ink-950"
                  : disabled
                    ? "border border-ink-700 text-mist-400/50"
                    : "border border-ink-600 text-mist-300 hover:bg-ink-800"
              }`}
            >
              {option === "qa" ? "Q&A" : option}
            </button>
          );
        })}
      </div>

      {tab === "summary" ? (
        f.has_summary && payload ? (
          <SummaryViewer payload={payload} />
        ) : f.has_summary ? (
          <CardSkeleton lines={6} />
        ) : (
          <EmptyState
            title="No summary yet"
            hint={
              f.state === "summarized"
                ? "Summary is being loaded."
                : "The filing has not completed summarisation."
            }
          />
        )
      ) : null}

      {tab === "metrics" ? (
        payload && payload.key_metrics?.length ? (
          <div className="card overflow-x-auto p-5">
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead>
                <tr className="border-b border-ink-700 text-[11px] uppercase tracking-wider text-mist-400">
                  <th className="py-2 pr-3">Metric</th>
                  <th className="py-2 pr-3">Value</th>
                  <th className="py-2 pr-3">YoY</th>
                  <th className="py-2 pr-3">Period</th>
                  <th className="py-2">Context</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {payload.key_metrics.map((metric, index) => (
                  <tr key={index}>
                    <td className="py-2 pr-3 text-mist-200">{metric.metric}</td>
                    <td className="tabular py-2 pr-3 text-accent-400">{metric.value}</td>
                    <td className="tabular py-2 pr-3">{metric.change_yoy ?? "—"}</td>
                    <td className="py-2 pr-3">{metric.period ?? "—"}</td>
                    <td className="py-2 text-mist-400">{metric.context ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState title="No metrics extracted" />
        )
      ) : null}

      {tab === "guidance" ? (
        payload && payload.guidance?.length ? (
          <ul className="card space-y-3 p-5">
            {payload.guidance.map((item, index) => (
              <li key={index} className="text-sm leading-relaxed">
                {item.area ? (
                  <span className="mr-2 rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[11px] text-accent-400">
                    {item.area}
                  </span>
                ) : null}
                <span className="text-mist-300">{item.point}</span>
                {item.timeline ? (
                  <span className="ml-1.5 font-mono text-[11px] text-mist-400">
                    [{item.timeline}]
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState
            title="No explicit guidance in this call"
            hint="Forward-looking numeric guidance appears here; directional outlook is under Summary."
          />
        )
      ) : null}

      {tab === "risks" ? (
        payload && payload.risks?.length ? (
          <ul className="card space-y-2.5 p-5">
            {payload.risks.map((risk, index) => (
              <li key={index} className="text-sm leading-relaxed text-mist-300">
                • {risk.point}
                {risk.page ? (
                  <span className="ml-1.5 font-mono text-[11px] text-mist-400">
                    (p. {risk.page})
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState title="No risks called out" />
        )
      ) : null}

      {tab === "qa" ? (
        payload && payload.notable_qa?.length ? (
          <ul className="card space-y-4 p-5">
            {payload.notable_qa.map((qa, index) => (
              <li key={index} className="space-y-1.5">
                <div className="text-sm font-medium text-mist-200">
                  <span className="text-accent-400">Q</span>
                  <span className="ml-2">
                    {qa.asked_by}
                    {qa.asked_by_role ? (
                      <span className="text-mist-400"> · {qa.asked_by_role}</span>
                    ) : null}
                  </span>
                </div>
                <div className="text-sm text-mist-300">{qa.question}</div>
                <div className="text-sm text-mist-300">
                  <span className="font-semibold text-accent-400">A</span>
                  <span className="ml-2">{qa.answer}</span>
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState title="No analyst Q&A captured" />
        )
      ) : null}

      {tab === "transcript" ? <TranscriptPane filingId={filingId} /> : null}

      {tab === "source" ? (
        <div className="card space-y-3 p-5 text-sm">
          <div>
            <div className="text-xs uppercase tracking-wider text-mist-400">
              Source document
            </div>
            {f.source_url ? (
              <a
                className="break-all text-accent-400 hover:underline"
                href={f.source_url}
                target="_blank"
                rel="noreferrer noopener"
              >
                {f.source_url}
              </a>
            ) : (
              <span className="text-mist-400">no source URL recorded</span>
            )}
          </div>
          <div className="flex flex-wrap gap-3">
            {f.document_sha256 ? (
              <a
                className="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-300 hover:bg-ink-800"
                href={`/api/v1/documents/${f.document_sha256}.pdf`}
                target="_blank"
                rel="noreferrer noopener"
              >
                open original PDF
              </a>
            ) : (
              <span className="text-xs text-mist-400">PDF not downloaded yet</span>
            )}
            {f.transcript ? (
              <a
                className="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-300 hover:bg-ink-800"
                href={`/api/v1/filings/${f.id}/transcript.txt`}
                target="_blank"
                rel="noreferrer noopener"
              >
                extracted text
              </a>
            ) : null}
            {f.has_summary ? (
              <a
                className="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-300 hover:bg-ink-800"
                href={`/api/v1/filings/${f.id}/summary.md`}
                download={`filing-${f.id}-summary.md`}
                target="_blank"
                rel="noreferrer noopener"
              >
                download markdown
              </a>
            ) : null}
            {f.has_summary && f.latest_summary_id ? (
              <a
                className="rounded-lg border border-ink-600 px-3 py-1.5 text-xs text-mist-300 hover:bg-ink-800"
                href={`/api/v1/summaries/${f.latest_summary_id}`}
                download={`filing-${f.id}-summary.json`}
                target="_blank"
                rel="noreferrer noopener"
              >
                download JSON
              </a>
            ) : null}
          </div>
          <div className="text-xs text-mist-400">
            sha256: <span className="font-mono">{f.document_sha256 ?? "—"}</span>
          </div>
          {f.duplicate_of_filing_id ? (
            <div className="text-xs text-violet-300">
              duplicate of filing #{f.duplicate_of_filing_id} (identical PDF
              already processed — content-addressed dedup)
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
