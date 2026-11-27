export type FilingState =
  | "discovered"
  | "queued"
  | "downloading"
  | "verifying"
  | "extracting"
  | "summarizing"
  | "validating"
  | "summarized"
  | "duplicate"
  | "not_a_transcript"
  | "audio_only"
  | "awaiting_transcript"
  | "needs_ocr"
  | "retry_wait"
  | "download_failed"
  | "unavailable"
  | "failed";

export interface Page {
  total: number;
  limit: number;
  offset: number;
}

export interface Company {
  id: number;
  name: string;
  slug: string;
  sector: string | null;
  nse_symbol: string | null;
  bse_code: string | null;
  filings_count: number;
  latest_summary_id: number | null;
}

export interface Filing {
  id: number;
  company_id: number;
  company_name: string | null;
  state: FilingState;
  quarter: string | null;
  call_date: string | null;
  source: string;
  source_url: string | null;
  discovered_at: string | null;
  completed_at: string | null;
  attempts: number;
  error_count: number;
  failure_reason: string | null;
  needs_ocr: boolean;
  is_audio_only: boolean;
  duplicate_of_filing_id: number | null;
  document_sha256: string | null;
  has_summary: boolean;
  announcement?: {
    id: number;
    headline: string;
    posted_at: string | null;
    subcategory: string | null;
  } | null;
  transcript?: {
    n_pages: number;
    word_count: number;
    speaker_count: number;
    extraction_mode: string;
  } | null;
  latest_summary_id?: number | null;
}

export interface Announcement {
  id: number;
  exchange: string;
  external_id: string | null;
  company_id: number | null;
  headline: string;
  subcategory: string | null;
  posted_at: string | null;
  attachment_url: string | null;
  is_transcript: boolean;
  is_audio_only: boolean;
  quarter_hint: string | null;
  call_date: string | null;
}

export interface EvidencePoint {
  point: string;
  evidence?: string | null;
  page?: number | null;
}

export interface CommentaryItem extends EvidencePoint {
  speaker?: string | null;
  tone?: string | null;
}

export interface GuidanceItem extends EvidencePoint {
  area?: string | null;
  timeline?: string | null;
}

export interface KeyMetric {
  metric: string;
  value: string;
  change_yoy?: string | null;
  period?: string | null;
  context?: string | null;
  evidence?: string | null;
  page?: number | null;
}

export interface SegmentPerformance {
  segment: string;
  notes: string;
  evidence?: string | null;
  page?: number | null;
}

export interface NotableQa {
  question: string;
  answer: string;
  asked_by: string;
  asked_by_role?: string | null;
  topic?: string | null;
  evidence?: string | null;
  page?: number | null;
}

export interface ManagementSentiment {
  overall: "positive" | "neutral" | "cautious" | "negative";
  confidence: number;
  tone_score?: number | null;
  rationale: string;
}

export interface GroundingReport {
  points_checked: number;
  points_dropped: number;
  numeric_checks_failed: number;
  forward_look_checks_failed: number;
  verdict: "pass" | "warning";
  notes: string[];
}

export interface SummaryPayload {
  schema_version: string;
  company: string;
  quarter: string;
  call_date?: string | null;
  nse_symbol?: string | null;
  bse_code?: string | null;
  source: string;
  source_url?: string | null;
  tldr: EvidencePoint[];
  key_developments: EvidencePoint[];
  management_commentary: CommentaryItem[];
  financial_performance: EvidencePoint[];
  revenue_profitability: EvidencePoint[];
  segment_performance: SegmentPerformance[];
  guidance: GuidanceItem[];
  management_outlook: EvidencePoint[];
  key_metrics: KeyMetric[];
  notable_qa: NotableQa[];
  risks: EvidencePoint[];
  strategic_initiatives: EvidencePoint[];
  management_sentiment: ManagementSentiment;
  missing_fields: string[];
  grounding?: GroundingReport | null;
  processing?: {
    provider?: string | null;
    model?: string | null;
    prompt_version?: string;
    chunks?: number;
    duration_s?: number;
    warnings?: string[];
  } | null;
}

export interface SummaryMeta {
  id: number;
  filing_id: number;
  company_id: number;
  quarter: string | null;
  schema_version: string;
  is_latest: boolean;
  provider: string | null;
  model: string | null;
  prompt_version: string | null;
  created_at: string | null;
  tldr?: EvidencePoint[];
  sentiment?: ManagementSentiment;
}

export interface Job {
  id: number;
  kind: string;
  status: string;
  filing_id: number | null;
  attempts: number;
  run_after: string | null;
  started_at: string | null;
  finished_at: string | null;
  last_error: string | null;
}

export interface Stats {
  companies: number;
  filings_total: number;
  filings_by_state: Record<string, number>;
  summaries_total: number;
  transcripts_total: number;
  announcements_total: number;
  documents_total: number;
  last_poll: {
    id: number;
    exchange: string | null;
    mode: string;
    started_at: string | null;
    finished_at: string | null;
    status: string;
    announcements_seen: number;
    transcripts_found: number;
    filings_created: number;
    duplicates: number;
  } | null;
  worker_heartbeat: string | null;
}

export interface PipelineEventMessage {
  type: string;
  message?: string;
  filing_id?: number | null;
  company?: string | null;
  state?: string | null;
  ts: string;
  event_id: string;
  data?: Record<string, unknown>;
}

export const FILING_STATES: FilingState[] = [
  "summarized",
  "queued",
  "downloading",
  "extracting",
  "summarizing",
  "retry_wait",
  "failed",
  "duplicate",
  "not_a_transcript",
  "download_failed",
  "needs_ocr",
  "audio_only",
];
