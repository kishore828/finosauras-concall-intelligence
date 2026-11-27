"use client";

import useSWR, { SWRConfiguration } from "swr";
import type {
  Announcement,
  Company,
  Filing,
  Job,
  Page,
  Stats,
  SummaryMeta,
  SummaryPayload,
} from "./types";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function fetcher<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) {
    let code = "http_error";
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(response.status, code, message);
  }
  return response.json() as Promise<T>;
}

export function useApi<T>(path: string | null, config?: SWRConfiguration) {
  return useSWR<T>(path, fetcher, {
    refreshInterval: 15000,
    revalidateOnFocus: false,
    ...config,
  });
}

export const api = {
  stats: () => fetcher<Stats>("/api/v1/stats"),
  companies: (search: string, limit = 100) =>
    fetcher<{ page: Page; items: Company[] }>(
      `/api/v1/companies?limit=${limit}${search ? `&search=${encodeURIComponent(search)}` : ""}`,
    ),
  company: (id: string | number) => fetcher<Company>(`/api/v1/companies/${id}`),
  filings: (params: Record<string, string | number | undefined>) => {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== "") query.set(key, String(value));
    }
    return fetcher<{ page: Page; items: Filing[] }>(`/api/v1/filings?${query}`);
  },
  filing: (id: string | number) => fetcher<Filing>(`/api/v1/filings/${id}`),
  announcements: (limit = 50) =>
    fetcher<{ page: Page; items: Announcement[] }>(
      `/api/v1/announcements?limit=${limit}`,
    ),
  jobs: (limit = 50) =>
    fetcher<{ page: Page; items: Job[] }>(`/api/v1/jobs?limit=${limit}`),
  summaries: (limit = 20) =>
    fetcher<{ page: Page; items: SummaryMeta[] }>(
      `/api/v1/summaries?latest_only=true&limit=${limit}`,
    ),
  summary: (id: string | number) =>
    fetcher<{ id: number; filing_id: number; payload: SummaryPayload }>(
      `/api/v1/summaries/${id}`,
    ),
};

export async function triggerPoll(): Promise<Record<string, unknown>> {
  const response = await fetch("/api/v1/ingest/poll", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ exchanges: ["NSE", "BSE"] }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(
      response.status,
      body?.error?.code ?? "http_error",
      body?.error?.message ?? "Poll trigger failed",
    );
  }
  return response.json();
}
