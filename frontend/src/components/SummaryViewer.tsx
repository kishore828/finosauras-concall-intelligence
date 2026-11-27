import type { SummaryPayload } from "@/lib/types";
import { SentimentBadge } from "./badges";

function Bullets({
  items,
}: {
  items: { point: string; page?: number | null }[];
}) {
  return (
    <ul className="space-y-2">
      {items.map((item, index) => (
        <li key={index} className="flex gap-2 text-sm leading-relaxed">
          <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-accent-500" aria-hidden />
          <span>
            {item.point}
            {item.page ? (
              <span className="ml-1.5 font-mono text-[11px] text-mist-400">
                (p. {item.page})
              </span>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Section({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="card p-5">
      <h3 className="mb-3 text-sm font-semibold uppercase tracking-wider text-mist-400">
        {title}
      </h3>
      {children}
    </section>
  );
}

export function SummaryViewer({ payload }: { payload: SummaryPayload }) {
  const has = (list: unknown[] | undefined | null) =>
    Array.isArray(list) && list.length > 0;

  return (
    <div className="space-y-4">
      <Section title="TL;DR">
        <Bullets items={payload.tldr ?? []} />
      </Section>

      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-ink-700 bg-ink-850 px-4 py-3 text-xs text-mist-400">
        <SentimentBadge
          overall={payload.management_sentiment?.overall ?? "neutral"}
          confidence={payload.management_sentiment?.confidence ?? 0}
        />
        <span>{payload.management_sentiment?.rationale}</span>
        {payload.grounding ? (
          <span className="ml-auto font-mono">
            grounding: {payload.grounding.verdict} ·{" "}
            {payload.grounding.points_checked} checked ·{" "}
            {payload.grounding.points_dropped} dropped
          </span>
        ) : null}
      </div>

      {has(payload.key_developments) ? (
        <Section title="Key business developments">
          <Bullets items={payload.key_developments} />
        </Section>
      ) : null}

      {has(payload.management_commentary) ? (
        <Section title="Management commentary">
          <ul className="space-y-3">
            {payload.management_commentary!.map((item, index) => (
              <li key={index} className="text-sm leading-relaxed">
                <span className="font-medium text-mist-200">
                  {item.speaker ?? "Management"}
                </span>
                {item.tone ? (
                  <span className="ml-2 text-[11px] uppercase tracking-wide text-mist-400">
                    {item.tone}
                  </span>
                ) : null}
                <span className="text-mist-300"> — {item.point}</span>
                {item.page ? (
                  <span className="ml-1.5 font-mono text-[11px] text-mist-400">
                    (p. {item.page})
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {has(payload.financial_performance) || has(payload.revenue_profitability) ? (
        <Section title="Financial performance">
          {has(payload.financial_performance) ? (
            <Bullets items={payload.financial_performance} />
          ) : null}
          {has(payload.revenue_profitability) ? (
            <div className={has(payload.financial_performance) ? "mt-4" : ""}>
              <h4 className="mb-2 text-xs font-semibold uppercase tracking-wider text-mist-400">
                Revenue &amp; profitability
              </h4>
              <Bullets items={payload.revenue_profitability} />
            </div>
          ) : null}
        </Section>
      ) : null}

      {has(payload.key_metrics) ? (
        <Section title="Key metrics">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-sm">
              <thead>
                <tr className="border-b border-ink-700 text-[11px] uppercase tracking-wider text-mist-400">
                  <th className="py-2 pr-3 font-medium">Metric</th>
                  <th className="py-2 pr-3 font-medium">Value</th>
                  <th className="py-2 pr-3 font-medium">YoY</th>
                  <th className="py-2 pr-3 font-medium">Period</th>
                  <th className="py-2 font-medium">Context</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {payload.key_metrics!.map((metric, index) => (
                  <tr key={index} className="align-top">
                    <td className="py-2 pr-3 text-mist-200">{metric.metric}</td>
                    <td className="tabular py-2 pr-3 font-medium text-accent-400">
                      {metric.value}
                    </td>
                    <td className="tabular py-2 pr-3 text-mist-300">
                      {metric.change_yoy ?? "—"}
                    </td>
                    <td className="py-2 pr-3 text-mist-400">
                      {metric.period ?? "—"}
                    </td>
                    <td className="py-2 text-mist-400">{metric.context ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      ) : null}

      {has(payload.segment_performance) ? (
        <Section title="Segment performance">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[420px] text-left text-sm">
              <thead>
                <tr className="border-b border-ink-700 text-[11px] uppercase tracking-wider text-mist-400">
                  <th className="py-2 pr-3 font-medium">Segment</th>
                  <th className="py-2 font-medium">Notes</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-ink-700/60">
                {payload.segment_performance!.map((segment, index) => (
                  <tr key={index} className="align-top">
                    <td className="py-2 pr-3 font-medium text-mist-200">
                      {segment.segment}
                    </td>
                    <td className="py-2 text-mist-300">{segment.notes}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Section>
      ) : null}

      {has(payload.guidance) ? (
        <Section title="Guidance (forward-looking)">
          <ul className="space-y-2">
            {payload.guidance!.map((item, index) => (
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
                {item.page ? (
                  <span className="ml-1 font-mono text-[11px] text-mist-400">
                    (p. {item.page})
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {has(payload.management_outlook) ? (
        <Section title="Management outlook">
          <Bullets items={payload.management_outlook} />
        </Section>
      ) : null}

      {has(payload.notable_qa) ? (
        <Section title="Notable analyst Q&A">
          <ul className="space-y-4">
            {payload.notable_qa!.map((qa, index) => (
              <li key={index} className="space-y-1.5">
                <div className="text-sm font-medium text-mist-200">
                  <span className="text-accent-400">Q</span>
                  <span className="ml-2">
                    {qa.asked_by}
                    {qa.asked_by_role ? (
                      <span className="text-mist-400"> · {qa.asked_by_role}</span>
                    ) : null}
                  </span>
                  {qa.topic ? (
                    <span className="ml-2 rounded bg-ink-700 px-1.5 py-0.5 font-mono text-[11px] text-mist-300">
                      {qa.topic}
                    </span>
                  ) : null}
                </div>
                <div className="text-sm text-mist-300">{qa.question}</div>
                <div className="text-sm leading-relaxed text-mist-300">
                  <span className="font-semibold text-accent-400">A</span>
                  <span className="ml-2">{qa.answer}</span>
                  {qa.page ? (
                    <span className="ml-1.5 font-mono text-[11px] text-mist-400">
                      (p. {qa.page})
                    </span>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {has(payload.risks) ? (
        <Section title="Risks & concerns">
          <Bullets items={payload.risks} />
        </Section>
      ) : null}

      {has(payload.strategic_initiatives) ? (
        <Section title="Strategic initiatives">
          <Bullets items={payload.strategic_initiatives} />
        </Section>
      ) : null}

      {payload.missing_fields?.length ? (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 px-4 py-3 text-xs text-amber-200/90">
          Information gaps (explicitly absent from the transcript):{" "}
          {payload.missing_fields.join(", ")}
        </div>
      ) : null}

      {payload.processing ? (
        <div className="text-[11px] text-mist-400">
          model {payload.processing.model} via {payload.processing.provider} ·
          prompt {payload.processing.prompt_version} · {payload.processing.chunks}{" "}
          chunks · {payload.processing.duration_s}s
          {payload.processing.warnings?.length
            ? ` · warnings: ${payload.processing.warnings.length}`
            : ""}
        </div>
      ) : null}
    </div>
  );
}
