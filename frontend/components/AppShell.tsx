"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  Briefcase,
  ClipboardCheck,
  LayoutDashboard,
  Settings,
  UserCircle,
  WifiOff,
  CheckCircle2,
} from "lucide-react";
import { apiFetch } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: LayoutDashboard },
  { href: "/jobs", label: "Jobs Queue", icon: Briefcase },
  { href: "/applications", label: "Applications", icon: ClipboardCheck },
  { href: "/profile", label: "Profile & Q&A", icon: UserCircle },
  { href: "/settings", label: "Settings", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [online, setOnline] = useState<boolean | null>(null);
  const [ollamaOnline, setOllamaOnline] = useState(false);

  useEffect(() => {
    let active = true;
    const check = async () => {
      try {
        const res = await apiFetch<{ status: string; ollama: { online: boolean } }>("/api/health");
        if (active) {
          setOnline(res.status === "ok");
          setOllamaOnline(Boolean(res.ollama?.online));
        }
      } catch {
        if (active) {
          setOnline(false);
          setOllamaOnline(false);
        }
      }
    };
    check();
    const timer = setInterval(check, 20000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, []);

  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      <aside className="w-full md:w-60 shrink-0 border-b md:border-b-0 md:border-r border-slate-800 bg-slate-950/80 p-4 flex flex-col justify-between">
        <div>
          <div className="mb-6 flex items-center gap-2.5 px-2">
            <div className="h-8 w-8 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center text-blue-400 font-bold text-sm">
              JA
            </div>
            <div>
              <p className="font-semibold text-sm text-white leading-tight">Job Agent</p>
              <p className="text-[11px] text-slate-400">SQLite · Local-First · ₹0</p>
            </div>
          </div>

          <nav className="flex md:flex-col gap-1 overflow-x-auto pb-1 md:pb-0">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active =
                item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium whitespace-nowrap transition ${
                    active
                      ? "bg-blue-600/20 text-blue-300 border border-blue-500/30"
                      : "text-slate-400 hover:bg-slate-900 hover:text-slate-100 border border-transparent"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="hidden md:block mt-6 rounded-lg border border-slate-800 bg-slate-900/70 p-3 text-xs space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Local API</span>
            {online === null ? (
              <span className="text-slate-500">checking...</span>
            ) : online ? (
              <span className="inline-flex items-center gap-1 text-emerald-400">
                <CheckCircle2 className="h-3.5 w-3.5" /> Online
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-rose-400">
                <WifiOff className="h-3.5 w-3.5" /> Offline
              </span>
            )}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-slate-400">Ollama LLM</span>
            <span className={ollamaOnline ? "text-emerald-400" : "text-amber-400"}>
              {ollamaOnline ? "Ready" : "Heuristic mode"}
            </span>
          </div>
        </div>
      </aside>

      <main className="flex-1 p-5 md:p-8 max-w-6xl w-full mx-auto">
        {online === false && (
          <div className="mb-5 flex items-start gap-3 rounded-xl border border-amber-700/60 bg-amber-950/50 p-4 text-sm text-amber-200">
            <WifiOff className="h-5 w-5 shrink-0 mt-0.5 text-amber-400" />
            <div>
              <p className="font-semibold">Local Python agent is offline</p>
              <p className="text-amber-200/80 mt-0.5">
                Start your local FastAPI backend (`start-local.ps1` or `uvicorn app.main:app`) so this dashboard can read and write your SQLite database.
              </p>
            </div>
          </div>
        )}
        {children}
      </main>
    </div>
  );
}
