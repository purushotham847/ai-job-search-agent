export const API_BASE =
  (process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000").replace(/\/+$/, "");

const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN || "";

export function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const headers: Record<string, string> = { ...(extra || {}) };
  if (API_TOKEN) {
    headers["Authorization"] = `Bearer ${API_TOKEN}`;
  }
  return headers;
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const headers = authHeaders(
    isFormData
      ? (init?.headers as Record<string, string> | undefined)
      : {
          "Content-Type": "application/json",
          ...((init?.headers as Record<string, string> | undefined) || {}),
        }
  );
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      if (data?.detail) message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      // ignore non-JSON errors
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export function documentUrl(relKey: string): string {
  if (!relKey) return "";
  return `${API_BASE}/api/documents/${relKey}`;
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const res = await fetch(`${API_BASE}${path}`, { headers: authHeaders() });
  if (!res.ok) throw new Error(`Download failed (${res.status})`);
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export function scoreColor(score: number | null | undefined): string {
  if (score == null) return "bg-slate-800 text-slate-300 border-slate-700";
  if (score >= 75) return "bg-emerald-950/70 text-emerald-300 border-emerald-800";
  if (score >= 50) return "bg-amber-950/70 text-amber-300 border-amber-800";
  return "bg-rose-950/70 text-rose-300 border-rose-800";
}

export function statusBadge(status: string): string {
  const map: Record<string, string> = {
    new: "bg-sky-950/70 text-sky-300 border-sky-800",
    approved: "bg-indigo-950/70 text-indigo-300 border-indigo-800",
    skipped: "bg-slate-800 text-slate-400 border-slate-700",
    applied: "bg-emerald-950/70 text-emerald-300 border-emerald-800",
    saved: "bg-slate-800 text-slate-300 border-slate-700",
    tailoring: "bg-violet-950/70 text-violet-300 border-violet-800",
    ready_for_review: "bg-amber-950/70 text-amber-300 border-amber-800",
    submitted: "bg-blue-950/70 text-blue-300 border-blue-800",
    interview: "bg-emerald-950/70 text-emerald-300 border-emerald-800",
    offer: "bg-teal-950/80 text-teal-200 border-teal-700",
    rejected: "bg-rose-950/70 text-rose-300 border-rose-800",
    withdrawn: "bg-slate-800 text-slate-400 border-slate-700",
    completed: "bg-emerald-950/70 text-emerald-300 border-emerald-800",
    running: "bg-amber-950/70 text-amber-300 border-amber-800",
    failed: "bg-rose-950/70 text-rose-300 border-rose-800",
    completed_with_errors: "bg-amber-950/70 text-amber-300 border-amber-800",
  };
  return map[status] || "bg-slate-800 text-slate-300 border-slate-700";
}

export function tierBadge(tier: number | null | undefined): { label: string; className: string } {
  if (tier === 1) {
    return {
      label: "P1 · Bengaluru",
      className: "bg-emerald-950/80 text-emerald-200 border-emerald-700",
    };
  }
  if (tier === 2) {
    return {
      label: "P2 · Remote",
      className: "bg-sky-950/80 text-sky-200 border-sky-700",
    };
  }
  if (tier === 3) {
    return {
      label: "P3 · India",
      className: "bg-amber-950/80 text-amber-200 border-amber-700",
    };
  }
  return {
    label: "Excluded",
    className: "bg-rose-950/70 text-rose-300 border-rose-800",
  };
}

export interface Job {
  id: number;
  company: string;
  title: string;
  location: string;
  work_mode: string;
  source: string;
  source_url: string;
  description: string;
  match_score: number | null;
  match_summary: string;
  matched_skills: string[];
  missing_skills: string[];
  scoring_mode: string;
  location_tier?: number;
  location_reason?: string;
  status: string;
  discovered_at: string;
  updated_at: string;
}

export interface ApplicationAnswer {
  id: number;
  application_id: number;
  question_text: string;
  answer_text: string;
  source: string;
  updated_at: string;
}

export interface StatusHistory {
  id: number;
  old_status: string;
  new_status: string;
  note: string;
  changed_at: string;
}

export interface ApplicationItem {
  id: number;
  job_id: number;
  company: string;
  title: string;
  location: string;
  work_mode: string;
  source_url: string;
  description: string;
  match_score: number | null;
  matched_skills: string[];
  missing_skills: string[];
  location_tier?: number;
  location_reason?: string;
  status: string;
  resume_version: number;
  resume_path: string;
  cover_letter_path: string;
  tailored_summary: string;
  tailored_bullets: string[];
  cover_letter_text: string;
  grounding_warnings?: string[];
  confirmation_ref: string;
  evidence_path: string;
  applied_at: string | null;
  notes: string;
  updated_at: string;
  answers?: ApplicationAnswer[];
  history?: StatusHistory[];
}

export interface Profile {
  full_name: string;
  email: string;
  phone: string;
  location: string;
  headline: string;
  summary: string;
  linkedin_url: string;
  github_url: string;
  portfolio_url: string;
  target_roles: string;
  target_locations: string;
  skills: string[];
  master_resume_text: string;
  master_resume_path: string;
  master_resume_filename: string;
  preferences: Record<string, unknown>;
  updated_at: string;
}

export interface QABankItem {
  id: number;
  question_key: string;
  question_text: string;
  answer_text: string;
  tags: string;
  updated_at: string;
}

export interface JobSource {
  id: number;
  name: string;
  source_type: "greenhouse" | "lever" | "ashby" | "rss";
  identifier: string;
  enabled: boolean;
  last_fetched_at: string | null;
  last_status: string | null;
}

export interface AgentRun {
  id: number;
  run_type: string;
  status: string;
  items_processed: number;
  summary: string;
  error_log: string;
  started_at: string;
  finished_at: string | null;
}
