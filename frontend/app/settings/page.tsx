"use client";

import { useEffect, useState } from "react";
import {
  DatabaseBackup,
  Download,
  FileSpreadsheet,
  Plus,
  Save,
  Trash2,
} from "lucide-react";
import { apiFetch, downloadFile, JobSource } from "@/lib/api";

interface SettingsData {
  ollama_base_url: string;
  ollama_model: string;
  auto_score_on_discover: boolean;
  llm_provider: "ollama" | "openai_compatible";
  llm_api_base_url: string;
  llm_api_key_set: boolean;
  ollama_status: { online: boolean; models: string[]; error?: string };
  playwright: { installed: boolean; setup_hint: string };
  data_dir: string;
  auth_enabled: boolean;
  cors_origins: string[];
}

interface BackupItem {
  filename: string;
  size_bytes: number;
  created_at: string;
}

export default function SettingsPage() {
  const [settings, setSettings] = useState<SettingsData | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [sources, setSources] = useState<JobSource[]>([]);
  const [backups, setBackups] = useState<BackupItem[]>([]);
  const [newSource, setNewSource] = useState({
    name: "",
    source_type: "greenhouse" as JobSource["source_type"],
    identifier: "",
  });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = async () => {
    try {
      const [s, src, bk] = await Promise.all([
        apiFetch<SettingsData>("/api/settings"),
        apiFetch<JobSource[]>("/api/sources"),
        apiFetch<BackupItem[]>("/api/backups"),
      ]);
      setSettings(s);
      setSources(src);
      setBackups(bk);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load settings");
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleSaveSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!settings) return;
    setError("");
    try {
      const updated = await apiFetch<SettingsData>("/api/settings", {
        method: "PUT",
        body: JSON.stringify({
          ollama_base_url: settings.ollama_base_url,
          ollama_model: settings.ollama_model,
          auto_score_on_discover: settings.auto_score_on_discover,
          llm_provider: settings.llm_provider,
          llm_api_base_url: settings.llm_api_base_url,
          ...(apiKeyInput.trim() ? { llm_api_key: apiKeyInput.trim() } : {}),
        }),
      });
      setSettings(updated);
      setApiKeyInput("");
      setMessage("Settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save settings");
    }
  };

  const handleAddSource = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    try {
      await apiFetch("/api/sources", {
        method: "POST",
        body: JSON.stringify({ ...newSource, enabled: true }),
      });
      setNewSource({ name: "", source_type: "greenhouse", identifier: "" });
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add source");
    }
  };

  const handleToggleSource = async (src: JobSource) => {
    await apiFetch(`/api/sources/${src.id}`, {
      method: "PATCH",
      body: JSON.stringify({ enabled: !src.enabled }),
    });
    load();
  };

  const handleDeleteSource = async (id: number) => {
    await apiFetch(`/api/sources/${id}`, { method: "DELETE" });
    load();
  };

  const handleRunBackup = async () => {
    setError("");
    try {
      const res = await apiFetch<{ filename: string }>("/api/backups/run", { method: "POST" });
      setMessage(`SQLite backup created: ${res.filename}`);
      load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backup failed");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Settings, Sources & Backups</h1>
        <p className="text-sm text-slate-400 mt-1">
          Configure local Ollama inference, permitted job discovery boards, exports, and SQLite snapshots.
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

      {settings && (
        <form onSubmit={handleSaveSettings} className="card space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
              LLM Extraction &amp; Scoring Engine
            </h2>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-xs ${
                (settings.llm_provider === "openai_compatible" && settings.llm_api_key_set) ||
                settings.ollama_status.online
                  ? "border-emerald-800 bg-emerald-950/60 text-emerald-300"
                  : "border-amber-800 bg-amber-950/60 text-amber-300"
              }`}
            >
              {settings.llm_provider === "openai_compatible" && settings.llm_api_key_set
                ? "OpenAI-Compatible API Configured"
                : settings.ollama_status.online
                  ? "Ollama Online"
                  : "Deterministic Fallback Active"}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="text-xs text-slate-400">LLM Provider</label>
              <select
                className="input mt-1"
                value={settings.llm_provider || "ollama"}
                onChange={(e) =>
                  setSettings({
                    ...settings,
                    llm_provider: e.target.value as SettingsData["llm_provider"],
                  })
                }
              >
                <option value="ollama">Local Ollama (₹0, private)</option>
                <option value="openai_compatible">Free OpenAI-compatible API (Groq / Gemini / OpenRouter)</option>
              </select>
            </div>
            <div>
              <label className="text-xs text-slate-400">Model Name</label>
              <input
                className="input mt-1"
                list="ollama-models"
                value={settings.ollama_model}
                onChange={(e) => setSettings({ ...settings, ollama_model: e.target.value })}
                placeholder="e.g. llama3.2:3b or llama-3.1-8b-instant"
              />
              <datalist id="ollama-models">
                {settings.ollama_status.models.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </div>
          </div>

          {settings.llm_provider === "openai_compatible" ? (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="text-xs text-slate-400">API Base URL</label>
                <input
                  className="input mt-1"
                  value={settings.llm_api_base_url || ""}
                  onChange={(e) => setSettings({ ...settings, llm_api_base_url: e.target.value })}
                  placeholder="https://api.groq.com/openai/v1"
                />
              </div>
              <div>
                <label className="text-xs text-slate-400">
                  API Key {settings.llm_api_key_set ? "(saved locally)" : "(stored only in local SQLite)"}
                </label>
                <input
                  type="password"
                  className="input mt-1"
                  value={apiKeyInput}
                  onChange={(e) => setApiKeyInput(e.target.value)}
                  placeholder={settings.llm_api_key_set ? "Leave blank to keep existing key" : "Paste free-tier API key"}
                />
              </div>
            </div>
          ) : (
            <div>
              <label className="text-xs text-slate-400">Ollama Base URL</label>
              <input
                className="input mt-1"
                value={settings.ollama_base_url}
                onChange={(e) => setSettings({ ...settings, ollama_base_url: e.target.value })}
              />
            </div>
          )}

          <label className="flex items-center gap-2 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={settings.auto_score_on_discover}
              onChange={(e) =>
                setSettings({ ...settings, auto_score_on_discover: e.target.checked })
              }
            />
            Automatically score newly discovered jobs
          </label>

          <div className="text-xs text-slate-400 space-y-1 pt-2 border-t border-slate-800">
            <p>Local data directory: <code className="text-slate-200">{settings.data_dir}</code></p>
            <p>
              Playwright status:{" "}
              <span className={settings.playwright.installed ? "text-emerald-300" : "text-amber-300"}>
                {settings.playwright.installed ? "Installed" : settings.playwright.setup_hint}
              </span>
            </p>
            <p>
              API Bearer Auth:{" "}
              <span className={settings.auth_enabled ? "text-emerald-300" : "text-slate-300"}>
                {settings.auth_enabled ? "Enabled (ready for Vercel + tunnel)" : "Disabled (local-only mode)"}
              </span>
            </p>
          </div>

          <div className="flex justify-end">
            <button type="submit" className="btn-primary">
              <Save className="h-4 w-4" /> Save Settings
            </button>
          </div>
        </form>
      )}

      <div className="card space-y-4">
        <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
          Optional Custom Job Sources (Extra Boards)
        </h2>
        <p className="text-xs text-slate-400">
          Not required — <span className="text-slate-200">Find Jobs from My Resume</span> already searches 38 free public sources automatically (Remotive, Jobicy, Arbeitnow, RemoteOK, Himalayas, Working Nomads, We Work Remotely, NoDesk, HN Who is Hiring, plus 29 verified Greenhouse / Lever / Ashby boards hiring in Bengaluru, India &amp; remote). Add extra company slugs here if you want more tracked.
        </p>
        <div className="space-y-2">
          {!sources.length ? (
            <p className="text-sm text-slate-500">
              Add a Greenhouse slug (e.g. `stripe`), Lever slug, Ashby slug, or an RSS/Atom job feed URL.
            </p>
          ) : (
            sources.map((src) => (
              <div key={src.id} className="rounded-lg border border-slate-800 bg-slate-900/60 p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <div>
                  <p className="text-sm font-medium text-white">
                    {src.name}{" "}
                    <span className="text-xs font-normal text-blue-300">({src.source_type})</span>
                  </p>
                  <p className="text-xs text-slate-400 break-all">{src.identifier}</p>
                  {src.last_status && (
                    <p className="text-[11px] text-slate-500 mt-0.5">
                      Last: {src.last_status} {src.last_fetched_at ? `· ${src.last_fetched_at.slice(0, 16)}` : ""}
                    </p>
                  )}
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => handleToggleSource(src)}
                    className={`rounded-full border px-2.5 py-0.5 text-xs ${
                      src.enabled
                        ? "border-emerald-800 bg-emerald-950/60 text-emerald-300"
                        : "border-slate-700 bg-slate-800 text-slate-400"
                    }`}
                  >
                    {src.enabled ? "Enabled" : "Paused"}
                  </button>
                  <button onClick={() => handleDeleteSource(src.id)} className="text-slate-500 hover:text-rose-400">
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <form onSubmit={handleAddSource} className="pt-3 border-t border-slate-800 grid grid-cols-1 sm:grid-cols-4 gap-2">
          <input
            required
            className="input"
            placeholder="Label (e.g. Stripe)"
            value={newSource.name}
            onChange={(e) => setNewSource({ ...newSource, name: e.target.value })}
          />
          <select
            className="input"
            value={newSource.source_type}
            onChange={(e) =>
              setNewSource({ ...newSource, source_type: e.target.value as JobSource["source_type"] })
            }
          >
            <option value="greenhouse">Greenhouse slug</option>
            <option value="lever">Lever slug</option>
            <option value="ashby">Ashby slug</option>
            <option value="rss">RSS / Atom URL</option>
          </select>
          <input
            required
            className="input"
            placeholder={newSource.source_type === "rss" ? "https://.../jobs.rss" : "company-slug"}
            value={newSource.identifier}
            onChange={(e) => setNewSource({ ...newSource, identifier: e.target.value })}
          />
          <button type="submit" className="btn-primary">
            <Plus className="h-4 w-4" /> Add Source
          </button>
        </form>
      </div>

      <div className="card space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-white uppercase tracking-wide">
            Exports & SQLite Backups
          </h2>
          <div className="flex flex-wrap gap-2">
            <button onClick={() => downloadFile("/api/exports/csv", "job_applications.csv")} className="btn-secondary text-xs">
              <Download className="h-3.5 w-3.5" /> Export CSV
            </button>
            <button onClick={() => downloadFile("/api/exports/xlsx", "job_applications.xlsx")} className="btn-secondary text-xs">
              <FileSpreadsheet className="h-3.5 w-3.5" /> Export Excel
            </button>
            <button onClick={handleRunBackup} className="btn-primary text-xs">
              <DatabaseBackup className="h-3.5 w-3.5" /> Backup SQLite Now
            </button>
          </div>
        </div>

        {!backups.length ? (
          <p className="text-sm text-slate-500">No snapshots yet. Click &quot;Backup SQLite Now&quot; to create one safely via SQLite&apos;s backup API.</p>
        ) : (
          <ul className="divide-y divide-slate-800 text-xs">
            {backups.map((b) => (
              <li key={b.filename} className="py-2 flex items-center justify-between">
                <span className="font-mono text-slate-200">{b.filename}</span>
                <span className="text-slate-400">
                  {(b.size_bytes / 1024).toFixed(1)} KB · {b.created_at.replace("T", " ").slice(0, 16)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
