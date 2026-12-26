"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  Briefcase,
  ClipboardCheck,
  DatabaseBackup,
  Sparkles,
} from "lucide-react";
import { AgentRun, apiFetch, scoreColor, statusBadge } from "@/lib/api";

interface Stats {
  total_jobs: number;
  total_applications: number;
  avg_match_score: number;
  jobs_by_status: Record<string, number>;
  applications_by_status: Record<string, number>;
  backup_count: number;
  last_backup_at: string | null;
  recent_runs: AgentRun[];
  recent_applications: {
    id: number;
    company: string;
    title: string;
    status: string;
    match_score: number | null;
    updated_at: string;
  }[];
}

const FUNNEL_ORDER = [
  "saved",
  "ready_for_review",
  "submitted",
  "interview",
  "offer",
  "rejected",
];

export default function OverviewPage() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    apiFetch<Stats>("/api/stats")
      .then(setStats)
      .catch((e: Error) => setError(e.message));
  }, []);

  const maxBucket = Math.max(
    1,
    ...FUNNEL_ORDER.map((k) => stats?.applications_by_status?.[k] || 0)
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Overview</h1>
          <p className="text-sm text-slate-400 mt-1">
            All records stored locally in SQLite (`applications.db`) with ₹0 hosting cost.
          </p>
        </div>
        <div className="flex gap-2">
          <Link href="/jobs" className="btn-secondary">
            <Briefcase className="h-4 w-4" /> Find / Add Jobs
          </Link>
          <Link href="/applications" className="btn-primary">
            <ClipboardCheck className="h-4 w-4" /> Track Applications
          </Link>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-800/70 bg-rose-950/50 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="card">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wide">
            <span>Jobs Discovered</span>
            <Briefcase className="h-4 w-4 text-sky-400" />
          </div>
          <p className="text-3xl font-bold text-white mt-2">{stats?.total_jobs ?? "—"}</p>
          <p className="text-xs text-slate-400 mt-1">
            {stats?.jobs_by_status?.new ?? 0} awaiting review
          </p>
        </div>

        <div className="card">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wide">
            <span>Applications</span>
            <ClipboardCheck className="h-4 w-4 text-blue-400" />
          </div>
          <p className="text-3xl font-bold text-white mt-2">{stats?.total_applications ?? "—"}</p>
          <p className="text-xs text-slate-400 mt-1">
            {stats?.applications_by_status?.submitted ?? 0} submitted
          </p>
        </div>

        <div className="card">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wide">
            <span>Avg Match Score</span>
            <Sparkles className="h-4 w-4 text-emerald-400" />
          </div>
          <p className="text-3xl font-bold text-white mt-2">
            {stats ? `${stats.avg_match_score}%` : "—"}
          </p>
          <p className="text-xs text-slate-400 mt-1">Ollama / heuristic fit scoring</p>
        </div>

        <div className="card">
          <div className="flex items-center justify-between text-slate-400 text-xs uppercase tracking-wide">
            <span>SQLite Backups</span>
            <DatabaseBackup className="h-4 w-4 text-violet-400" />
          </div>
          <p className="text-3xl font-bold text-white mt-2">{stats?.backup_count ?? "—"}</p>
          <p className="text-xs text-slate-400 mt-1 truncate">
            {stats?.last_backup_at ? `Last: ${stats.last_backup_at.slice(0, 10)}` : "No backup yet"}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card space-y-4">
          <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
            Application Pipeline
          </h2>
          <div className="space-y-3">
            {FUNNEL_ORDER.map((stage) => {
              const count = stats?.applications_by_status?.[stage] || 0;
              const pct = Math.round((count / maxBucket) * 100);
              return (
                <div key={stage} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="capitalize text-slate-300">{stage.replaceAll("_", " ")}</span>
                    <span className="text-slate-400 font-medium">{count}</span>
                  </div>
                  <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className="h-full rounded-full bg-blue-500 transition-all"
                      style={{ width: `${count > 0 ? Math.max(pct, 6) : 0}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="card space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              Recent Applications
            </h2>
            <Link
              href="/applications"
              className="text-xs text-blue-400 hover:text-blue-300 inline-flex items-center gap-1"
            >
              View all <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </div>
          {!stats?.recent_applications?.length ? (
            <p className="text-sm text-slate-500 py-6 text-center">
              No applications yet. Approve a job from the Jobs Queue to get started.
            </p>
          ) : (
            <div className="divide-y divide-slate-800">
              {stats.recent_applications.map((app) => (
                <Link
                  key={app.id}
                  href={`/applications/${app.id}`}
                  className="py-2.5 flex items-center justify-between gap-3 hover:bg-slate-800/40 -mx-2 px-2 rounded-lg transition"
                >
                  <div className="min-w-0">
                    <p className="text-sm font-medium text-white truncate">{app.title}</p>
                    <p className="text-xs text-slate-400 truncate">{app.company}</p>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    {app.match_score != null && (
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${scoreColor(app.match_score)}`}
                      >
                        {app.match_score}%
                      </span>
                    )}
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[11px] capitalize ${statusBadge(app.status)}`}
                    >
                      {app.status.replaceAll("_", " ")}
                    </span>
                  </div>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card space-y-3">
        <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
          Recent Agent Activity
        </h2>
        {!stats?.recent_runs?.length ? (
          <p className="text-sm text-slate-500">No agent runs recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-slate-400 border-b border-slate-800">
                  <th className="py-2 pr-4">Type</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Summary</th>
                  <th className="py-2">Started</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {stats.recent_runs.map((run) => (
                  <tr key={run.id}>
                    <td className="py-2 pr-4 text-slate-200 whitespace-nowrap">{run.run_type}</td>
                    <td className="py-2 pr-4">
                      <span className={`rounded-full border px-2 py-0.5 text-[11px] ${statusBadge(run.status)}`}>
                        {run.status}
                      </span>
                    </td>
                    <td className="py-2 pr-4 text-slate-300">{run.summary}</td>
                    <td className="py-2 text-xs text-slate-500 whitespace-nowrap">
                      {run.started_at.replace("T", " ").slice(0, 16)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
