"use client";

import { useEffect, useState } from "react";
import { Plus, Save, Sparkles, Trash2, Upload } from "lucide-react";
import { API_BASE, apiFetch, authHeaders, Profile, QABankItem } from "@/lib/api";

export default function ProfilePage() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [skillsText, setSkillsText] = useState("");
  const [qaItems, setQaItems] = useState<QABankItem[]>([]);
  const [newQA, setNewQA] = useState({
    question_key: "",
    question_text: "",
    answer_text: "",
    tags: "",
  });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = async () => {
    try {
      const [p, qa] = await Promise.all([
        apiFetch<Profile>("/api/profile"),
        apiFetch<QABankItem[]>("/api/qa-bank"),
      ]);
      setProfile(p);
      setSkillsText((p.skills || []).join(", "));
      setQaItems(qa);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load profile");
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!profile) return;
    setError("");
    setMessage("");
    try {
      const updated = await apiFetch<Profile>("/api/profile", {
        method: "PUT",
        body: JSON.stringify({
          full_name: profile.full_name,
          email: profile.email,
          phone: profile.phone,
          location: profile.location,
          headline: profile.headline,
          summary: profile.summary,
          linkedin_url: profile.linkedin_url,
          github_url: profile.github_url,
          portfolio_url: profile.portfolio_url,
          target_roles: profile.target_roles,
          target_locations: profile.target_locations,
          skills: skillsText.split(",").map((s) => s.trim()).filter(Boolean),
          master_resume_text: profile.master_resume_text,
          preferences: profile.preferences || {},
        }),
      });
      setProfile(updated);
      setMessage("Profile saved to SQLite.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    }
  };

  const handleResumeUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    setError("");
    setMessage("");
    try {
      const res = await fetch(`${API_BASE}/api/profile/resume`, {
        method: "POST",
        headers: authHeaders(),
        body: fd,
      });
      if (!res.ok) throw new Error(`Upload failed (${res.status})`);
      const data = (await res.json()) as {
        profile: Profile;
        extracted_chars: number;
        auto_filled_fields: string[];
        qa_seeded_keys?: string[];
        parse_mode: string;
      };
      setProfile(data.profile);
      setSkillsText((data.profile.skills || []).join(", "));
      const parts = [`Uploaded ${file.name} (${data.extracted_chars} chars, mode: ${data.parse_mode}).`];
      if (data.auto_filled_fields?.length) {
        parts.push(`Extracted: ${data.auto_filled_fields.join(", ")}.`);
      }
      if (data.qa_seeded_keys?.length) {
        parts.push(`Auto-added ${data.qa_seeded_keys.length} Q&A Bank entries.`);
      }
      setMessage(parts.join(" "));
      // Refresh Q&A bank immediately to show newly seeded answers.
      const freshQa = await apiFetch<QABankItem[]>("/api/qa-bank");
      setQaItems(freshQa);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Resume upload failed");
    }
  };

  const handleParseText = async () => {
    if (!profile) return;
    setError("");
    setMessage("");
    try {
      // Save pasted resume text first so the backend parses the latest content.
      await apiFetch<Profile>("/api/profile", {
        method: "PUT",
        body: JSON.stringify({
          ...profile,
          skills: skillsText.split(",").map((s) => s.trim()).filter(Boolean),
          preferences: profile.preferences || {},
        }),
      });
      const data = await apiFetch<{
        profile: Profile;
        auto_filled_fields: string[];
        qa_seeded_keys?: string[];
        parse_mode: string;
      }>("/api/profile/parse-resume", { method: "POST" });
      setProfile(data.profile);
      setSkillsText((data.profile.skills || []).join(", "));
      const qaNote = data.qa_seeded_keys?.length
        ? ` Auto-added ${data.qa_seeded_keys.length} Q&A entry(s).`
        : "";
      setMessage(
        data.auto_filled_fields?.length
          ? `Extracted from resume text: ${data.auto_filled_fields.join(", ")} (${data.parse_mode}).${qaNote}`
          : `All detected fields are already filled.${qaNote}`
      );
      const freshQa = await apiFetch<QABankItem[]>("/api/qa-bank");
      setQaItems(freshQa);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not parse resume text");
    }
  };

  const handleAddQA = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await apiFetch("/api/qa-bank", {
        method: "POST",
        body: JSON.stringify(newQA),
      });
      setNewQA({ question_key: "", question_text: "", answer_text: "", tags: "" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add Q&A item");
    }
  };

  const handleDeleteQA = async (id: number) => {
    await apiFetch(`/api/qa-bank/${id}`, { method: "DELETE" });
    load();
  };

  if (!profile) {
    return <p className="text-sm text-slate-400">Loading profile...</p>;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Profile & Q&A Bank</h1>
        <p className="text-sm text-slate-400 mt-1">
          Source of truth for scoring, tailored resumes, cover letters, and form pre-filling.
        </p>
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

      <form onSubmit={handleSaveProfile} className="card space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
            Master Profile
          </h2>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={handleParseText}
              className="btn-secondary text-xs"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Auto-Fill from Resume Text
            </button>
            <label className="btn-secondary text-xs cursor-pointer">
              <Upload className="h-3.5 w-3.5" />
              Upload Master Resume (PDF / DOCX / TXT)
              <input type="file" accept=".pdf,.docx,.txt,.md" className="hidden" onChange={handleResumeUpload} />
            </label>
          </div>
        </div>

        {profile.master_resume_filename && (
          <p className="text-xs text-slate-400">
            Stored resume file: <span className="text-slate-200">{profile.master_resume_filename}</span>
          </p>
        )}

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
          <input className="input" placeholder="Full Name" value={profile.full_name} onChange={(e) => setProfile({ ...profile, full_name: e.target.value })} />
          <input className="input" placeholder="Email" value={profile.email} onChange={(e) => setProfile({ ...profile, email: e.target.value })} />
          <input className="input" placeholder="Phone" value={profile.phone} onChange={(e) => setProfile({ ...profile, phone: e.target.value })} />
          <input className="input" placeholder="Location" value={profile.location} onChange={(e) => setProfile({ ...profile, location: e.target.value })} />
          <input className="input sm:col-span-2" placeholder="Headline (e.g. Full-Stack Python & React Engineer)" value={profile.headline} onChange={(e) => setProfile({ ...profile, headline: e.target.value })} />
          <input className="input" placeholder="LinkedIn URL" value={profile.linkedin_url} onChange={(e) => setProfile({ ...profile, linkedin_url: e.target.value })} />
          <input className="input" placeholder="GitHub URL" value={profile.github_url} onChange={(e) => setProfile({ ...profile, github_url: e.target.value })} />
          <input className="input" placeholder="Portfolio URL" value={profile.portfolio_url} onChange={(e) => setProfile({ ...profile, portfolio_url: e.target.value })} />
          <input className="input sm:col-span-2" placeholder="Target Roles (comma-separated)" value={profile.target_roles} onChange={(e) => setProfile({ ...profile, target_roles: e.target.value })} />
          <input className="input" placeholder="Target Locations" value={profile.target_locations} onChange={(e) => setProfile({ ...profile, target_locations: e.target.value })} />
        </div>

        <input
          className="input"
          placeholder="Skills (comma-separated, e.g. Python, FastAPI, Next.js, SQL, Playwright)"
          value={skillsText}
          onChange={(e) => setSkillsText(e.target.value)}
        />
        <div className="rounded-lg border border-blue-900/50 bg-blue-950/20 p-3 text-xs text-slate-300 space-y-2">
          <p className="font-medium text-blue-200">3-Tier Job Search Location Policy (Discovery &amp; Scoring Priority)</p>
          <p className="text-slate-400">
            <span className="text-emerald-300 font-medium">P1:</span> Bengaluru / Bangalore (onsite &amp; hybrid) ·{" "}
            <span className="text-sky-300 font-medium">P2:</span> Remote (worldwide / India-eligible) ·{" "}
            <span className="text-amber-300 font-medium">P3:</span> Other India cities (Hyderabad, Pune, Mumbai, Chennai, NCR)
          </p>
          <div className="flex flex-col sm:flex-row sm:items-center gap-3">
            <label className="inline-flex items-center gap-2 text-slate-200">
              <input
                type="checkbox"
                checked={Boolean(
                  ((profile.preferences?.location_policy as Record<string, unknown> | undefined)
                    ?.enforce_filter_on_discover) ?? true
                )}
                onChange={(e) => {
                  const currentPolicy =
                    (profile.preferences?.location_policy as Record<string, unknown> | undefined) || {
                      allowed_cities: ["bangalore", "bengaluru", "blr"],
                      allow_onsite_in_cities: true,
                      allow_hybrid_in_cities: true,
                      allow_remote_anywhere: true,
                      allow_other_india_cities: true,
                    };
                  setProfile({
                    ...profile,
                    preferences: {
                      ...(profile.preferences || {}),
                      location_policy: {
                        ...currentPolicy,
                        enforce_filter_on_discover: e.target.checked,
                      },
                    },
                  });
                }}
              />
              Enforce filter during Find Jobs (reject US/EU-only remote)
            </label>
            <label className="inline-flex items-center gap-2 text-slate-200">
              <input
                type="checkbox"
                checked={Boolean(
                  ((profile.preferences?.location_policy as Record<string, unknown> | undefined)
                    ?.allow_other_india_cities) ?? true
                )}
                onChange={(e) => {
                  const currentPolicy =
                    (profile.preferences?.location_policy as Record<string, unknown> | undefined) || {
                      allowed_cities: ["bangalore", "bengaluru", "blr"],
                      allow_onsite_in_cities: true,
                      allow_hybrid_in_cities: true,
                      allow_remote_anywhere: true,
                      enforce_filter_on_discover: true,
                    };
                  setProfile({
                    ...profile,
                    preferences: {
                      ...(profile.preferences || {}),
                      location_policy: {
                        ...currentPolicy,
                        allow_other_india_cities: e.target.checked,
                      },
                    },
                  });
                }}
              />
              Include P3 other India cities
            </label>
          </div>
        </div>
        <textarea
          rows={3}
          className="input"
          placeholder="Short professional summary..."
          value={profile.summary}
          onChange={(e) => setProfile({ ...profile, summary: e.target.value })}
        />
        <textarea
          rows={7}
          className="input font-mono text-xs"
          placeholder="Master resume plain text (auto-populated when you upload a PDF/DOCX/TXT)..."
          value={profile.master_resume_text}
          onChange={(e) => setProfile({ ...profile, master_resume_text: e.target.value })}
        />
        <div className="flex justify-end">
          <button type="submit" className="btn-primary">
            <Save className="h-4 w-4" /> Save Profile
          </button>
        </div>
      </form>

      {(() => {
        const structured = (profile.preferences?.structured_resume || {}) as {
          years_experience?: string;
          education?: string[];
          work_experience?: string[];
          projects?: string[];
          certifications?: string[];
          languages?: string[];
        };
        const hasAny =
          structured.years_experience ||
          structured.education?.length ||
          structured.work_experience?.length ||
          structured.projects?.length ||
          structured.certifications?.length ||
          structured.languages?.length;
        if (!hasAny) return null;
        return (
          <div className="card space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
                Extracted Resume Structure
              </h2>
              {structured.years_experience && (
                <span className="rounded-full border border-blue-800 bg-blue-950/60 px-2.5 py-0.5 text-xs text-blue-200">
                  {structured.years_experience}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
              {structured.work_experience?.length ? (
                <div>
                  <p className="font-semibold text-slate-300 mb-1.5">Experience</p>
                  <ul className="space-y-1 text-slate-400 list-disc pl-4">
                    {structured.work_experience.slice(0, 8).map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {structured.education?.length ? (
                <div>
                  <p className="font-semibold text-slate-300 mb-1.5">Education</p>
                  <ul className="space-y-1 text-slate-400 list-disc pl-4">
                    {structured.education.slice(0, 5).map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {structured.projects?.length ? (
                <div>
                  <p className="font-semibold text-slate-300 mb-1.5">Projects</p>
                  <ul className="space-y-1 text-slate-400 list-disc pl-4">
                    {structured.projects.slice(0, 6).map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {(structured.certifications?.length || structured.languages?.length) ? (
                <div className="space-y-2">
                  {structured.certifications?.length ? (
                    <div>
                      <p className="font-semibold text-slate-300 mb-1">Certifications</p>
                      <p className="text-slate-400">{structured.certifications.join(" · ")}</p>
                    </div>
                  ) : null}
                  {structured.languages?.length ? (
                    <div>
                      <p className="font-semibold text-slate-300 mb-1">Languages</p>
                      <p className="text-slate-400">{structured.languages.join(", ")}</p>
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
          </div>
        );
      })()}

      <div className="card space-y-4">
        <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
          Reusable Q&A Bank
        </h2>
        <div className="space-y-2">
          {!qaItems.length ? (
            <p className="text-sm text-slate-500">
              Save factual answers you repeat often (notice period, work authorization, expected CTC, short bio).
            </p>
          ) : (
            qaItems.map((item) => (
              <div key={item.id} className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 flex items-start justify-between gap-3">
                <div className="space-y-1 min-w-0">
                  <p className="text-xs font-medium text-blue-300">{item.question_key}</p>
                  <p className="text-sm font-medium text-white">{item.question_text}</p>
                  <p className="text-xs text-slate-300 whitespace-pre-wrap">{item.answer_text}</p>
                </div>
                <button onClick={() => handleDeleteQA(item.id)} className="text-slate-500 hover:text-rose-400">
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))
          )}
        </div>

        <form onSubmit={handleAddQA} className="pt-3 border-t border-slate-800 space-y-2">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
            <input
              required
              className="input"
              placeholder="Short key (e.g. notice_period)"
              value={newQA.question_key}
              onChange={(e) => setNewQA({ ...newQA, question_key: e.target.value })}
            />
            <input
              className="input"
              placeholder="Tags (optional, e.g. hr, availability)"
              value={newQA.tags}
              onChange={(e) => setNewQA({ ...newQA, tags: e.target.value })}
            />
          </div>
          <input
            required
            className="input"
            placeholder="Question (e.g. What is your notice period?)"
            value={newQA.question_text}
            onChange={(e) => setNewQA({ ...newQA, question_text: e.target.value })}
          />
          <textarea
            required
            rows={2}
            className="input"
            placeholder="Your factual reusable answer"
            value={newQA.answer_text}
            onChange={(e) => setNewQA({ ...newQA, answer_text: e.target.value })}
          />
          <button type="submit" className="btn-secondary text-xs">
            <Plus className="h-3.5 w-3.5" /> Add to Q&A Bank
          </button>
        </form>
      </div>
    </div>
  );
}
