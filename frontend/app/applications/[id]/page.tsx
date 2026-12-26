"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  ArrowLeft,
  Bot,
  Download,
  ExternalLink,
  Plus,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import {
  apiFetch,
  ApplicationItem,
  authHeaders,
  API_BASE,
  documentUrl,
  scoreColor,
  statusBadge,
} from "@/lib/api";

const STATUS_OPTIONS = [
  "saved",
  "tailoring",
  "ready_for_review",
  "submitted",
  "interview",
  "offer",
  "rejected",
  "withdrawn",
];

export default function ApplicationDetailPage() {
  const params = useParams<{ id: string }>();
  const appId = params?.id;

  const [app, setApp] = useState<ApplicationItem | null>(null);
  const [status, setStatus] = useState("saved");
  const [confirmRef, setConfirmRef] = useState("");
  const [notes, setNotes] = useState("");
  const [coverText, setCoverText] = useState("");

  const [newQ, setNewQ] = useState("");
  const [newA, setNewA] = useState("");
  const [draftInput, setDraftInput] = useState("");

  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!appId) return;
    try {
      const data = await apiFetch<ApplicationItem>(`/api/applications/${appId}`);
      setApp(data);
      setStatus(data.status);
      setConfirmRef(data.confirmation_ref || "");
      setNotes(data.notes || "");
      setCoverText(data.cover_letter_text || "");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load application");
    }
  }, [appId]);

  useEffect(() => {
    load();
  }, [load]);

  const handleSave = async () => {
    if (!app) return;
    setBusy("save");
    setError("");
    try {
      const updated = await apiFetch<ApplicationItem>(`/api/applications/${app.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          status,
          confirmation_ref: confirmRef,
          notes,
          cover_letter_text: coverText,
        }),
      });
      setApp(updated);
      setMessage("Application saved.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Save failed");
    } finally {
      setBusy("");
    }
  };

  const handleTailor = async () => {
    if (!app) return;
    setBusy("tailor");
    setError("");
    setMessage("");
    try {
      const res = await apiFetch<{ application: ApplicationItem; generation_mode: string }>(
        `/api/applications/${app.id}/tailor`,
        { method: "POST" }
      );
      setApp(res.application);
      setStatus(res.application.status);
      setCoverText(res.application.cover_letter_text);
      setMessage(
        `Generated resume & cover letter PDFs v${res.application.resume_version} (mode: ${res.generation_mode}).`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Tailoring failed");
    } finally {
      setBusy("");
    }
  };

  const handleAssist = async () => {
    if (!app) return;
    setBusy("assist");
    setError("");
    try {
      const res = await apiFetch<{ message: string }>(`/api/applications/${app.id}/assist`, {
        method: "POST",
      });
      setMessage(res.message);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Playwright assist unavailable");
    } finally {
      setBusy("");
    }
  };

  const handleAddAnswer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!app || !newQ.trim()) return;
    try {
      await apiFetch(`/api/applications/${app.id}/answers`, {
        method: "POST",
        body: JSON.stringify({ question_text: newQ, answer_text: newA, source: "manual" }),
      });
      setNewQ("");
      setNewA("");
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save answer");
    }
  };

  const handleDraftAnswers = async () => {
    if (!app || !draftInput.trim()) return;
    const questions = draftInput
      .split("\n")
      .map((l) => l.trim())
      .filter(Boolean);
    if (!questions.length) return;
    setBusy("draft");
    try {
      await apiFetch(`/api/applications/${app.id}/draft-answers`, {
        method: "POST",
        body: JSON.stringify({ questions }),
      });
      setDraftInput("");
      setMessage(`Drafted ${questions.length} answer(s) using Q&A Bank + AI/fallback.`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Drafting failed");
    } finally {
      setBusy("");
    }
  };

  const handleDeleteAnswer = async (answerId: number) => {
    if (!app) return;
    await apiFetch(`/api/applications/${app.id}/answers/${answerId}`, { method: "DELETE" });
    load();
  };

  const handleEvidenceUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !app) return;
    const fd = new FormData();
    fd.append("file", file);
    setBusy("evidence");
    try {
      const res = await fetch(`${API_BASE}/api/applications/${app.id}/evidence`, {
        method: "POST",
        headers: authHeaders(),
        body: fd,
      });
      if (!res.ok) throw new Error(`Upload failed (${res.status})`);
      const updated = (await res.json()) as ApplicationItem;
      setApp(updated);
      setMessage("Submission confirmation evidence uploaded.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy("");
    }
  };

  if (!app) {
    return (
      <div className="space-y-4">
        <Link href="/applications" className="text-sm text-slate-400 hover:text-white inline-flex items-center gap-1">
          <ArrowLeft className="h-4 w-4" /> Back to Applications
        </Link>
        {error ? <p className="text-rose-300 text-sm">{error}</p> : <p className="text-slate-400 text-sm">Loading...</p>}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
        <div className="space-y-1">
          <Link href="/applications" className="text-xs text-slate-400 hover:text-white inline-flex items-center gap-1">
            <ArrowLeft className="h-3.5 w-3.5" /> Applications
          </Link>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-bold text-white">{app.title}</h1>
            <span className={`rounded-full border px-2 py-0.5 text-xs capitalize ${statusBadge(app.status)}`}>
              {app.status.replaceAll("_", " ")}
            </span>
            {app.match_score != null && (
              <span className={`rounded-full border px-2 py-0.5 text-xs font-medium ${scoreColor(app.match_score)}`}>
                {app.match_score}% match
              </span>
            )}
          </div>
          <p className="text-sm text-slate-300">
            {app.company} {app.location ? `· ${app.location}` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <a href={app.source_url} target="_blank" rel="noreferrer" className="btn-secondary">
            <ExternalLink className="h-4 w-4" /> Job Post
          </a>
          <button onClick={handleTailor} disabled={busy === "tailor"} className="btn-secondary">
            <Sparkles className="h-4 w-4" /> {busy === "tailor" ? "Generating..." : "Tailor Docs"}
          </button>
          <button onClick={handleAssist} disabled={busy === "assist"} className="btn-primary">
            <Bot className="h-4 w-4" /> Assist Apply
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

      {app.grounding_warnings && app.grounding_warnings.length > 0 && (
        <div className="rounded-lg border border-amber-700/70 bg-amber-950/40 p-3 text-xs text-amber-200 space-y-1">
          <p className="font-semibold">Fact-Check Critic Warnings (review before submitting)</p>
          <ul className="list-disc pl-4 space-y-0.5 text-amber-100/90">
            {app.grounding_warnings.map((w, idx) => (
              <li key={idx}>{w}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          <div className="card space-y-4">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              Status & Confirmation Record
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-slate-400">Status</label>
                <select className="input mt-1" value={status} onChange={(e) => setStatus(e.target.value)}>
                  {STATUS_OPTIONS.map((s) => (
                    <option key={s} value={s}>
                      {s.replaceAll("_", " ")}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="text-xs text-slate-400">Confirmation ID / Reference</label>
                <input
                  className="input mt-1"
                  value={confirmRef}
                  onChange={(e) => setConfirmRef(e.target.value)}
                  placeholder="e.g. GH-94821 or email subject"
                />
              </div>
            </div>
            <div>
              <label className="text-xs text-slate-400">Notes</label>
              <textarea
                rows={3}
                className="input mt-1"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="Recruiter contact, referral name, follow-up date..."
              />
            </div>
            <div>
              <label className="text-xs text-slate-400">Cover Letter Text</label>
              <textarea
                rows={6}
                className="input mt-1"
                value={coverText}
                onChange={(e) => setCoverText(e.target.value)}
                placeholder="Click 'Tailor Docs' to generate a draft, or write your own."
              />
            </div>
            <div className="flex justify-end">
              <button onClick={handleSave} disabled={busy === "save"} className="btn-primary">
                {busy === "save" ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </div>

          <div className="card space-y-4">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              Submitted Application Q&A Log
            </h2>
            <div className="space-y-2">
              {!app.answers?.length ? (
                <p className="text-sm text-slate-500">No form answers recorded yet.</p>
              ) : (
                app.answers.map((ans) => (
                  <div key={ans.id} className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 space-y-1">
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-medium text-slate-300">{ans.question_text}</p>
                      <div className="flex items-center gap-2 shrink-0">
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400">
                          {ans.source}
                        </span>
                        <button
                          onClick={() => handleDeleteAnswer(ans.id)}
                          className="text-slate-500 hover:text-rose-400"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                    <p className="text-sm text-white whitespace-pre-wrap">{ans.answer_text}</p>
                  </div>
                ))
              )}
            </div>

            <form onSubmit={handleAddAnswer} className="pt-2 border-t border-slate-800 space-y-2">
              <p className="text-xs font-medium text-slate-400">Record an exact submitted answer</p>
              <input
                className="input"
                placeholder="Form question"
                value={newQ}
                onChange={(e) => setNewQ(e.target.value)}
              />
              <textarea
                rows={2}
                className="input"
                placeholder="Exact answer submitted"
                value={newA}
                onChange={(e) => setNewA(e.target.value)}
              />
              <button type="submit" className="btn-secondary text-xs">
                <Plus className="h-3.5 w-3.5" /> Add Answer
              </button>
            </form>

            <div className="pt-2 border-t border-slate-800 space-y-2">
              <p className="text-xs font-medium text-slate-400">
                Auto-draft multiple questions (one per line, uses Q&A Bank + Ollama)
              </p>
              <textarea
                rows={3}
                className="input"
                placeholder={"Why do you want to work here?\nWhat is your notice period?"}
                value={draftInput}
                onChange={(e) => setDraftInput(e.target.value)}
              />
              <button onClick={handleDraftAnswers} disabled={busy === "draft"} className="btn-secondary text-xs">
                <Sparkles className="h-3.5 w-3.5" /> {busy === "draft" ? "Drafting..." : "Draft Answers"}
              </button>
            </div>
          </div>
        </div>

        <div className="space-y-6">
          <div className="card space-y-3">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              Generated Documents
            </h2>
            <p className="text-xs text-slate-400">
              Current version: {app.resume_version > 0 ? `v${app.resume_version}` : "none yet"}
            </p>
            <div className="space-y-2">
              {app.resume_path ? (
                <a
                  href={documentUrl(app.resume_path)}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-secondary w-full justify-between text-xs"
                >
                  <span>Tailored Resume PDF</span>
                  <Download className="h-3.5 w-3.5" />
                </a>
              ) : null}
              {app.cover_letter_path ? (
                <a
                  href={documentUrl(app.cover_letter_path)}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-secondary w-full justify-between text-xs"
                >
                  <span>Cover Letter PDF</span>
                  <Download className="h-3.5 w-3.5" />
                </a>
              ) : null}
            </div>
            <div className="pt-3 border-t border-slate-800 space-y-2">
              <p className="text-xs font-medium text-slate-300">Submission Evidence</p>
              {app.evidence_path && (
                <a
                  href={documentUrl(app.evidence_path)}
                  target="_blank"
                  rel="noreferrer"
                  className="btn-secondary w-full justify-between text-xs"
                >
                  <span>View Evidence File</span>
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
              <label className="btn-secondary w-full text-xs cursor-pointer">
                <Upload className="h-3.5 w-3.5" />
                {busy === "evidence" ? "Uploading..." : "Upload Screenshot / PDF"}
                <input type="file" className="hidden" onChange={handleEvidenceUpload} />
              </label>
            </div>
          </div>

          <div className="card space-y-3">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              Status History
            </h2>
            {!app.history?.length ? (
              <p className="text-xs text-slate-500">No changes logged yet.</p>
            ) : (
              <ol className="space-y-2.5 text-xs">
                {app.history.map((h) => (
                  <li key={h.id} className="border-l-2 border-slate-700 pl-3">
                    <p className="text-slate-200 font-medium capitalize">
                      {h.old_status ? `${h.old_status.replaceAll("_", " ")} → ` : ""}
                      {h.new_status.replaceAll("_", " ")}
                    </p>
                    {h.note && <p className="text-slate-400 mt-0.5">{h.note}</p>}
                    <p className="text-slate-500 mt-0.5">{h.changed_at.replace("T", " ").slice(0, 16)}</p>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
