"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  Check,
  ExternalLink,
  Filter,
  Link2,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import { AgentRun, apiFetch, Job, scoreColor, statusBadge, tierBadge } from "@/lib/api";

interface SearchPreview {
  queries: string[];
  target_locations: string;
  has_resume: boolean;
  auto_sources: string[];
  total_auto_sources?: number;
  custom_sources: number;
}

export default function JobsPage() {
  const router = useRouter();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [preview, setPreview] = useState<SearchPreview | null>(null);
  const [statusFilter, setStatusFilter] = useState("");
  const [tierFilter, setTierFilter] = useState(0);
  const [search, setSearch] = useState("");
  const [minScore, setMinScore] = useState(0);
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [discovering, setDiscovering] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [refiltering, setRefiltering] = useState(false);

  const [showAdd, setShowAdd] = useState(false);
  const [importUrl, setImportUrl] = useState("");
  const [manual, setManual] = useState({
    company: "",
    title: "",
    source_url: "",
    location: "",
    work_mode: "remote",
    description: "",
  });

  const loadJobs = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (statusFilter) qs.set("status", statusFilter);
      if (minScore > 0) qs.set("min_score", String(minScore));
      if (tierFilter > 0) qs.set("tier", String(tierFilter));
      if (search.trim()) qs.set("search", search.trim());
      const data = await apiFetch<Job[]>(`/api/jobs?${qs.toString()}`);
      setJobs(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load jobs");
    } finally {
      setLoading(false);
    }
  }, [statusFilter, minScore, tierFilter, search]);

  useEffect(() => {
    loadJobs();
    apiFetch<SearchPreview>("/api/jobs/search-preview")
      .then(setPreview)
      .catch(() => {});
  }, [loadJobs]);

  const handleDiscover = async () => {
    setDiscovering(true);
    setError("");
    setMessage("");
    try {
      const res = await apiFetch<{ run_id: number; queries: string[]; sources: number }>(
        "/api/jobs/discover",
        { method: "POST" }
      );
      setMessage(
        `Searching ${res.sources} public feeds using your resume keywords (${res.queries.join(", ")})...`
      );
      // Poll agent run until finished (up to ~120s for 38 feeds + ATS boards)
      for (let i = 0; i < 40; i++) {
        await new Promise((r) => setTimeout(r, 3000));
        const runs = await apiFetch<AgentRun[]>("/api/runs");
        const current = runs.find((r) => r.id === res.run_id);
        if (current && current.status !== "running") {
          setMessage(current.summary);
          if (current.error_log && current.status === "failed") {
            setError(current.error_log);
          }
          await loadJobs();
          break;
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Discovery failed");
    } finally {
      setDiscovering(false);
    }
  };

  const handleRefilter = async () => {
    setRefiltering(true);
    setError("");
    setMessage("");
    try {
      const res = await apiFetch<{
        kept: number;
        removed: number;
        tier_counts: { p1_bengaluru: number; p2_remote: number; p3_india: number };
      }>("/api/jobs/refilter?remove_ineligible=true", { method: "POST" });
      setMessage(
        `Re-filtered queue: ${res.removed} ineligible removed, ${res.kept} kept ` +
          `(P1 Bengaluru: ${res.tier_counts.p1_bengaluru}, P2 Remote: ${res.tier_counts.p2_remote}, P3 India: ${res.tier_counts.p3_india}).`
      );
      await loadJobs();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Re-filter failed");
    } finally {
      setRefiltering(false);
    }
  };

  const handleBatchPrepare = async () => {
    setPreparing(true);
    setError("");
    setMessage("");
    try {
      const res = await apiFetch<{ prepared_count: number; total_warnings: number }>(
        "/api/applications/batch-prepare",
        {
          method: "POST",
          body: JSON.stringify({
            top_n: 5,
            min_score: minScore,
            tier_filter: tierFilter,
          }),
        }
      );
      setMessage(
        `Auto-prepared ${res.prepared_count} top application(s) with tailored PDFs & Q&A Bank answers ` +
          `(${res.total_warnings} grounding warning(s)). Open Applications to review & run Smart Auto-Fill Queue.`
      );
      await loadJobs();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Batch prepare failed");
    } finally {
      setPreparing(false);
    }
  };

  const handleImportUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importUrl.trim()) return;
    setError("");
    setMessage("");
    try {
      const job = await apiFetch<Job>("/api/jobs/import-url", {
        method: "POST",
        body: JSON.stringify({ url: importUrl.trim(), auto_score: true }),
      });
      setImportUrl("");
      setMessage(`Imported "${job.title}" (${job.match_score ?? "—"}% match).`);
      loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "URL import failed");
    }
  };

  const handleCreateManual = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await apiFetch<Job>("/api/jobs", {
        method: "POST",
        body: JSON.stringify({ ...manual, auto_score: true }),
      });
      setManual({ company: "", title: "", source_url: "", location: "", work_mode: "remote", description: "" });
      setShowAdd(false);
      setMessage("Job added and scored.");
      loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add job");
    }
  };

  const handleApprove = async (job: Job) => {
    try {
      const app = await apiFetch<{ id: number }>("/api/applications", {
        method: "POST",
        body: JSON.stringify({ job_id: job.id, status: "saved" }),
      });
      router.push(`/applications/${app.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create application");
    }
  };

  const handleSkip = async (jobId: number) => {
    await apiFetch(`/api/jobs/${jobId}`, {
      method: "PATCH",
      body: JSON.stringify({ status: "skipped" }),
    });
    loadJobs();
  };

  const handleRescore = async (jobId: number) => {
    try {
      await apiFetch(`/api/jobs/${jobId}/score`, { method: "POST" });
      loadJobs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scoring failed");
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-end sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Jobs Queue</h1>
          <p className="text-sm text-slate-400 mt-1">
            Automatically searches free public job APIs using your resume — no job sources needed.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button onClick={handleRefilter} disabled={refiltering} className="btn-secondary" title="Re-apply 3-tier location filter and drop ineligible new jobs">
            <Filter className="h-4 w-4" /> {refiltering ? "Filtering..." : "Re-filter Queue"}
          </button>
          <button onClick={handleBatchPrepare} disabled={preparing} className="btn-secondary" title="Tailor PDFs, fact-check, and queue top 5 matching jobs">
            <Wand2 className="h-4 w-4" /> {preparing ? "Preparing..." : "Auto-Prepare Top 5"}
          </button>
          <button onClick={() => setShowAdd((v) => !v)} className="btn-secondary">
            <Plus className="h-4 w-4" /> Add Manually
          </button>
          <button onClick={handleDiscover} disabled={discovering} className="btn-primary">
            <RefreshCw className={`h-4 w-4 ${discovering ? "animate-spin" : ""}`} />
            {discovering ? "Searching..." : "Find Jobs from My Resume"}
          </button>
        </div>
      </div>

      {preview && (
        <div className="rounded-xl border border-blue-900/50 bg-blue-950/20 p-3.5 text-xs flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-blue-200 font-medium">Auto queries from resume:</span>
              {preview.queries.map((q) => (
                <span key={q} className="rounded bg-blue-900/50 border border-blue-800/70 px-2 py-0.5 text-blue-100">
                  {q}
                </span>
              ))}
            </div>
            <p className="text-slate-400">
              Location filter: <span className="text-slate-200">{preview.target_locations || "Bangalore onsite/hybrid; Remote anywhere"}</span>
              {" · "}Feeds: {preview.auto_sources.join(", ")}
              {preview.custom_sources > 0 ? ` + ${preview.custom_sources} custom` : ""}
            </p>
          </div>
          {!preview.has_resume && (
            <a href="/profile" className="text-amber-300 hover:underline shrink-0">
              Upload resume first →
            </a>
          )}
        </div>
      )}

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

      <form onSubmit={handleImportUrl} className="card flex flex-col sm:flex-row gap-2">
        <div className="relative flex-1">
          <Link2 className="h-4 w-4 text-slate-500 absolute left-3 top-2.5" />
          <input
            type="url"
            value={importUrl}
            onChange={(e) => setImportUrl(e.target.value)}
            placeholder="Paste a public job posting URL to import & score..."
            className="input pl-9"
          />
        </div>
        <button type="submit" className="btn-secondary shrink-0">
          Import URL
        </button>
      </form>

      {showAdd && (
        <form onSubmit={handleCreateManual} className="card space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold text-white text-sm">Add Job Manually</h2>
            <button type="button" onClick={() => setShowAdd(false)} className="text-slate-400 hover:text-white">
              <X className="h-4 w-4" />
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <input
              required
              className="input"
              placeholder="Company"
              value={manual.company}
              onChange={(e) => setManual({ ...manual, company: e.target.value })}
            />
            <input
              required
              className="input"
              placeholder="Job Title"
              value={manual.title}
              onChange={(e) => setManual({ ...manual, title: e.target.value })}
            />
            <input
              required
              type="url"
              className="input"
              placeholder="Application URL"
              value={manual.source_url}
              onChange={(e) => setManual({ ...manual, source_url: e.target.value })}
            />
            <input
              className="input"
              placeholder="Location (e.g. Bengaluru / Remote)"
              value={manual.location}
              onChange={(e) => setManual({ ...manual, location: e.target.value })}
            />
          </div>
          <textarea
            rows={4}
            className="input"
            placeholder="Paste the job description here for better scoring and resume tailoring..."
            value={manual.description}
            onChange={(e) => setManual({ ...manual, description: e.target.value })}
          />
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowAdd(false)} className="btn-secondary">
              Cancel
            </button>
            <button type="submit" className="btn-primary">
              Save & Score Job
            </button>
          </div>
        </form>
      )}

      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="h-4 w-4 text-slate-500 absolute left-3 top-2.5" />
          <input
            className="input pl-9"
            placeholder="Filter by company, role, location, or keyword..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <select
          className="input sm:w-44"
          value={tierFilter}
          onChange={(e) => setTierFilter(Number(e.target.value))}
        >
          <option value={0}>All priorities</option>
          <option value={1}>P1 · Bengaluru</option>
          <option value={2}>P2 · Remote (Global/IN)</option>
          <option value={3}>P3 · Other India</option>
        </select>
        <select
          className="input sm:w-36"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="">All statuses</option>
          <option value="new">New</option>
          <option value="approved">Approved</option>
          <option value="applied">Applied</option>
          <option value="skipped">Skipped</option>
        </select>
        <select
          className="input sm:w-40"
          value={minScore}
          onChange={(e) => setMinScore(Number(e.target.value))}
        >
          <option value={0}>Any score</option>
          <option value={50}>50%+ match</option>
          <option value={70}>70%+ match</option>
          <option value={85}>85%+ match</option>
        </select>
      </div>

      {loading ? (
        <p className="text-sm text-slate-400">Loading jobs...</p>
      ) : !jobs.length ? (
        <div className="card text-center py-10 space-y-2">
          <p className="text-white font-medium">No jobs in your queue yet</p>
          <p className="text-sm text-slate-400">
            Paste a URL above, add a job manually, or configure public ATS boards (Greenhouse / Lever / Ashby / RSS) in Settings.
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {jobs.map((job) => (
            <div key={job.id} className="card space-y-3">
              <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-semibold text-white">{job.title}</h3>
                    {(() => {
                      const tb = tierBadge(job.location_tier);
                      return (
                        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${tb.className}`}>
                          {tb.label}
                        </span>
                      );
                    })()}
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${scoreColor(job.match_score)}`}>
                      {job.match_score != null ? `${job.match_score}% match` : "Unscored"}
                    </span>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] capitalize ${statusBadge(job.status)}`}>
                      {job.status}
                    </span>
                  </div>
                  <p className="text-sm text-slate-300">
                    {job.company}
                    {job.location ? ` · ${job.location}` : ""}
                    {job.work_mode && job.work_mode !== "unknown" ? ` · ${job.work_mode}` : ""}
                    <span className="text-slate-500"> · {job.source}</span>
                  </p>
                  {job.match_summary && (
                    <p className="text-xs text-slate-400">{job.match_summary}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <a
                    href={job.source_url}
                    target="_blank"
                    rel="noreferrer"
                    className="btn-secondary text-xs py-1.5 px-2.5"
                  >
                    <ExternalLink className="h-3.5 w-3.5" /> Open
                  </a>
                  <button
                    onClick={() => handleRescore(job.id)}
                    className="btn-secondary text-xs py-1.5 px-2.5"
                    title="Re-score match"
                  >
                    <Sparkles className="h-3.5 w-3.5" /> Score
                  </button>
                  {job.status !== "skipped" && (
                    <button
                      onClick={() => handleSkip(job.id)}
                      className="btn-secondary text-xs py-1.5 px-2.5"
                    >
                      Skip
                    </button>
                  )}
                  <button
                    onClick={() => handleApprove(job)}
                    className="btn-primary text-xs py-1.5 px-3"
                  >
                    <Check className="h-3.5 w-3.5" />
                    {job.status === "approved" || job.status === "applied" ? "Open App" : "Approve"}
                  </button>
                </div>
              </div>

              {(job.matched_skills.length > 0 || job.missing_skills.length > 0) && (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {job.matched_skills.slice(0, 8).map((s) => (
                    <span key={`m-${s}`} className="rounded bg-emerald-950/60 border border-emerald-900 px-2 py-0.5 text-[11px] text-emerald-300">
                      {s}
                    </span>
                  ))}
                  {job.missing_skills.slice(0, 5).map((s) => (
                    <span key={`g-${s}`} className="rounded bg-rose-950/50 border border-rose-900/70 px-2 py-0.5 text-[11px] text-rose-300">
                      gap: {s}
                    </span>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
