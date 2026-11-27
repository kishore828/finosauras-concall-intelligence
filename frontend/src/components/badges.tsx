import type { FilingState } from "@/lib/types";

const STATE_STYLES: Record<string, string> = {
  summarized: "bg-accent-600/15 text-accent-400 border-accent-600/40",
  queued: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  downloading: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  verifying: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  extracting: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  summarizing: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  validating: "bg-sky-500/10 text-sky-300 border-sky-500/30",
  discovered: "bg-ink-700 text-mist-300 border-ink-600",
  duplicate: "bg-violet-500/10 text-violet-300 border-violet-500/30",
  not_a_transcript: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  audio_only: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  awaiting_transcript: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  needs_ocr: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  retry_wait: "bg-amber-500/10 text-amber-300 border-amber-500/30",
  failed: "bg-red-500/10 text-red-300 border-red-500/30",
  download_failed: "bg-red-500/10 text-red-300 border-red-500/30",
  unavailable: "bg-red-500/10 text-red-300 border-red-500/30",
};

const IN_FLIGHT = new Set([
  "discovered",
  "queued",
  "downloading",
  "verifying",
  "extracting",
  "summarizing",
  "validating",
  "retry_wait",
]);

export function StatusBadge({
  state,
  pulse,
}: {
  state: string;
  pulse?: boolean;
}) {
  const style = STATE_STYLES[state] ?? "bg-ink-700 text-mist-300 border-ink-600";
  const animate = pulse ?? IN_FLIGHT.has(state);
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${style}`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full bg-current ${
          animate ? "pulse-dot" : ""
        }`}
        aria-hidden
      />
      {state.replaceAll("_", " ")}
    </span>
  );
}

export function StateBadgeFor(state: FilingState) {
  return <StatusBadge state={state} />;
}

export function SentimentBadge({
  overall,
  confidence,
}: {
  overall: string;
  confidence: number;
}) {
  const styles: Record<string, string> = {
    positive: "bg-accent-600/15 text-accent-400 border-accent-600/40",
    neutral: "bg-sky-500/10 text-sky-300 border-sky-500/30",
    cautious: "bg-amber-500/10 text-amber-300 border-amber-500/30",
    negative: "bg-red-500/10 text-red-300 border-red-500/30",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
        styles[overall] ?? styles.neutral
      }`}
      title={`confidence ${confidence}`}
    >
      tone: {overall}
    </span>
  );
}

export function QuarterTag({ quarter }: { quarter: string | null | undefined }) {
  if (!quarter) {
    return <span className="text-xs text-mist-400">quarter unknown</span>;
  }
  return (
    <span className="rounded-md bg-ink-700 px-2 py-0.5 font-mono text-xs text-mist-200">
      {quarter}
    </span>
  );
}
