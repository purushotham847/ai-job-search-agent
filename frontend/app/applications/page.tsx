"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Bot, Download, FileSpreadsheet } from "lucide-react";
import {
  apiFetch,
  ApplicationItem,
  downloadFile,
  scoreColor,
  statusBadge,
  tierBadge,
} from "@/lib/api";

const STATUSES = [
  "",
  "saved",
  "ready_for_review",
  "submitted",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
];

export default function ApplicationsPage() {
  const [apps, setApps] = useState<ApplicationItem[]>([]);
  const [status, setStatus] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [launching, setLaunching] = useState(false);

  const handleLaunchQueue = async () => {
    setLaunching(true);
    setError("");
    setMessage("");
    try {
      const res = await apiFetch<{ message: string }>("/api/applications/assist-queue", {
        method: "POST",
        body: JSON.stringify({ limit: 5 }),
      });
      setMessage(res.message);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not start Smart Auto-Fill queue");
    } finally {
      setLaunching(false);
    }
  };

  useEffect(() => {
    const qs = status ? `?status=${encodeURIComponent(status)}` : "";
    apiFetch<ApplicationItem[]>(`/api/applications${qs}`)
      .then(setApps)
      .catch((e: Error) => setError(e.message));
  }, [status]);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Applications</h1>
          <p className="text-sm text-slate-400 mt-1">
            Full audit trail of every resume version, submitted answer, timestamp, and confirmation screenshot.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={handleLaunchQueue}
            disabled={launching}
            className="btn-primary"
            title="Opens up to 5 ready applications sequentially in Chromium with Smart Auto-Fill"
          >
            <Bot className="h-4 w-4" /> {launching ? "Launching..." : "Smart Auto-Fill Queue"}
          </button>
          <button
            onClick={() => downloadFile("/api/exports/csv", "job_applications.csv")}
            className="btn-secondary"
          >
            <Download className="h-4 w-4" /> CSV
          </button>
          <button
            onClick={() => downloadFile("/api/exports/xlsx", "job_applications.xlsx")}
            className="btn-secondary"
          >
            <FileSpreadsheet className="h-4 w-4" /> Excel (.xlsx)
          </button>
        </div>
      </div>

      {message && (
        <div className="rounded-lg border border-emerald-800/70 bg-emerald-950/50 p-3 text-sm text-emerald-200">
          {message}
        </div>
      )}

      {error && (
        <div className="rounded-lg border border-rose-800/70 bg-rose-950/50 p-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      <div className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button
            key={s || "all"}
            onClick={() => setStatus(s)}
            className={`rounded-full border px-3 py-1 text-xs capitalize transition ${
              status === s
                ? "border-blue-500 bg-blue-600/20 text-blue-200"
                : "border-slate-800 bg-slate-900 text-slate-400 hover:text-white"
            }`}
          >
            {s ? s.replaceAll("_", " ") : "All"}
          </button>
        ))}
      </div>

      {!apps.length ? (
        <div className="card text-center py-10 space-y-2">
          <p className="text-white font-medium">No applications match this filter</p>
          <p className="text-sm text-slate-400">
            Approve a job from the{" "}
            <Link href="/jobs" className="text-blue-400 hover:underline">
              Jobs Queue
            </Link>{" "}
            to start tailoring and tracking.
          </p>
        </div>
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-xs text-slate-400 border-b border-slate-800">
                <th className="py-3 px-4">Role / Company</th>
                <th className="py-3 px-4">Priority</th>
                <th className="py-3 px-4">Match</th>
                <th className="py-3 px-4">Status</th>
                <th className="py-3 px-4">Docs / Check</th>
                <th className="py-3 px-4">Applied</th>
                <th className="py-3 px-4">Updated</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {apps.map((app) => (
                <tr key={app.id} className="hover:bg-slate-800/40 transition">
                  <td className="py-3 px-4">
                    <Link href={`/applications/${app.id}`} className="block group">
                      <p className="font-medium text-white group-hover:text-blue-300">
                        {app.title}
                      </p>
                      <p className="text-xs text-slate-400">{app.company}</p>
                    </Link>
                  </td>
                  <td className="py-3 px-4 whitespace-nowrap">
                    {(() => {
                      const tb = tierBadge(app.location_tier);
                      return (
                        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${tb.className}`}>
                          {tb.label}
                        </span>
                      );
                    })()}
                  </td>
                  <td className="py-3 px-4">
                    {app.match_score != null ? (
                      <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${scoreColor(app.match_score)}`}>
                        {app.match_score}%
                      </span>
                    ) : (
                      <span className="text-xs text-slate-500">—</span>
                    )}
                  </td>
                  <td className="py-3 px-4">
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] capitalize ${statusBadge(app.status)}`}>
                      {app.status.replaceAll("_", " ")}
                    </span>
                  </td>
                  <td className="py-3 px-4 text-xs text-slate-300 whitespace-nowrap">
                    {app.resume_version > 0 ? `v${app.resume_version}` : "None"}
                    {app.resume_version > 0 && (
                      app.grounding_warnings?.length
                        ? <span className="ml-1.5 text-amber-300">⚠ {app.grounding_warnings.length}</span>
                        : <span className="ml-1.5 text-emerald-400">✓</span>
                    )}
                    {app.evidence_path ? " · Evidence" : ""}
                  </td>
                  <td className="py-3 px-4 text-xs text-slate-400 whitespace-nowrap">
                    {app.applied_at ? app.applied_at.slice(0, 10) : "—"}
                  </td>
                  <td className="py-3 px-4 text-xs text-slate-500 whitespace-nowrap">
                    {app.updated_at.slice(0, 10)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
