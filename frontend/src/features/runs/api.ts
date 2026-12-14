import { request } from "../../api/client";

export interface Run {
  id: string;
  question: string;
  status: string;
  stage: string | null;
  state_version: number;
  created_at: string;
  updated_at: string;
}

export const runIdPattern = /^[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12}$/i;

export function createRun(question: string) {
  return request<Run>("/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
}

export function getRun(id: string, signal: AbortSignal) {
  return request<Run>(`/runs/${encodeURIComponent(id)}`, { signal });
}
