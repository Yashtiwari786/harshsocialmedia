"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AnalyticsSummary,
  api,
  DashboardStats,
  HardwareProfile,
  JobSummary,
  PublishOverview,
} from "@/lib/api";
import { JobDetailModal } from "./JobDetailModal";

interface Props {
  username: string;
  onLogout: () => void;
}

const STAGE_ORDER = ["discover", "research", "script", "voice", "subtitles", "visuals", "render"];

export function Dashboard({ username, onLogout }: Props) {
  const [tab, setTab] = useState<"today" | "platforms" | "analytics">("today");
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [hw, setHw] = useState<HardwareProfile | null>(null);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [selectedJob, setSelectedJob] = useState<string | null>(null);
  const [lang, setLang] = useState<"en" | "hi" | "hinglish">("en");
  const [customTopic, setCustomTopic] = useState("");
  const [durationSec, setDurationSec] = useState<number>(30);
  const [userTake, setUserTake] = useState("");
  const [generating, setGenerating] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [pubOverview, setPubOverview] = useState<PublishOverview | null>(null);
  const [comfy, setComfy] = useState<{ available: boolean; cuda_available: boolean; mode: string } | null>(null);
  const [analytics, setAnalytics] = useState<AnalyticsSummary | null>(null);

  // Encrypted OAuth token form state
  const [tokenPlatform, setTokenPlatform] = useState<"youtube" | "facebook" | "instagram">("youtube");
  const [accessToken, setAccessToken] = useState("");
  const [extraId, setExtraId] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [savingToken, setSavingToken] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [s, j, h] = await Promise.all([api.stats(), api.jobs(), api.hardware()]);
      setStats(s);
      setJobs(j.jobs);
      setHw(h);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to load data");
    }
  }, []);

  const refreshExtras = useCallback(async () => {
    try {
      const [po, cf, an] = await Promise.all([
        api.publishStatus(),
        api.comfyStatus(),
        api.analyticsSummary(),
      ]);
      setPubOverview(po);
      setComfy(cf);
      setAnalytics(an);
    } catch {
      // ignore if backend just restarted
    }
  }, []);

  useEffect(() => {
    refresh();
    refreshExtras();
    const timer = setInterval(refresh, 8000);
    return () => clearInterval(timer);
  }, [refresh, refreshExtras]);

  async function handleGenerate() {
    setGenerating(true);
    setNotice(null);
    try {
      const res = await api.generate({
        language: lang,
        topic_index: 0,
        user_take: userTake,
        custom_topic: customTopic.trim() || undefined,
        target_duration_sec: durationSec,
      });
      setNotice(
        `Queued new job ${res.job_id} (${lang}, ${durationSec}s${
          customTopic.trim() ? `, topic: "${customTopic.trim()}"` : ""
        }). It will update automatically as stages complete.`
      );
      setCustomTopic("");
      setUserTake("");
      refresh();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not start generation");
    } finally {
      setGenerating(false);
    }
  }

  async function handleApproveAll() {
    setNotice(null);
    try {
      const res = await api.approveAll();
      setNotice(
        `Approved ${res.approved.length} video(s).${
          res.blocked.length > 0 ? ` Blocked ${res.blocked.length} by Quality Gate.` : ""
        }`
      );
      refresh();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Approve all failed");
    }
  }

  async function handleSaveToken(e: React.FormEvent) {
    e.preventDefault();
    setSavingToken(true);
    setNotice(null);
    try {
      const payload: Record<string, unknown> = {
        access_token: accessToken,
        expires_at: expiresAt || null,
      };
      if (tokenPlatform === "facebook") payload.page_id = extraId;
      if (tokenPlatform === "instagram") payload.ig_user_id = extraId;
      await api.savePlatformToken(tokenPlatform, payload);
      setAccessToken("");
      setExtraId("");
      setExpiresAt("");
      setNotice(`Saved encrypted OAuth credentials for ${tokenPlatform}.`);
      refreshExtras();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Failed to save token");
    } finally {
      setSavingToken(false);
    }
  }

  async function handleLogout() {
    await api.logout().catch(() => {});
    onLogout();
  }

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/80 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white">
              Free AI Content Factory
            </h1>
            <p className="text-xs text-slate-400">
              v1.1 • Self-Hosted • Zero Paid APIs • Logged in as {username}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {(["today", "platforms", "analytics"] as const).map((t) => (
              <button
                key={t}
                onClick={() => {
                  setTab(t);
                  if (t !== "today") refreshExtras();
                }}
                className={`rounded-lg px-3.5 py-2 text-xs font-medium capitalize transition ${
                  tab === t
                    ? "bg-cyan-500 text-slate-950"
                    : "border border-slate-700 bg-slate-800/70 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {t}
              </button>
            ))}
            <a
              href={api.dailyZipUrl()}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Daily ZIP
            </a>
            <button
              onClick={handleLogout}
              className="rounded-lg border border-slate-700 px-3.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
            >
              Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-6">
        {notice && (
          <div className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-4 py-2.5 text-xs text-cyan-200">
            {notice}
          </div>
        )}

        {tab === "today" && (
          <>
            <section className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-6">
              {[
                ["Topics", stats?.topics_discovered ?? 0, "text-cyan-300"],
                ["Scripts", stats?.scripts_generated ?? 0, "text-sky-300"],
                ["Rendered", stats?.videos_rendered ?? 0, "text-indigo-300"],
                ["Awaiting Review", stats?.awaiting_approval ?? 0, "text-amber-300"],
                ["Approved", stats?.approved ?? 0, "text-emerald-300"],
                ["Failed", stats?.failed_jobs ?? 0, "text-rose-300"],
              ].map(([label, val, color]) => (
                <div key={String(label)} className="rounded-xl border border-slate-800 bg-slate-900 p-4">
                  <p className="text-xs text-slate-400">{label}</p>
                  <p className={`mt-1 text-2xl font-bold ${color}`}>{val}</p>
                </div>
              ))}
            </section>

            <section className="grid gap-4 lg:grid-cols-3">
              <div className="rounded-xl border border-slate-800 bg-slate-900 p-5 lg:col-span-2">
                <h2 className="text-sm font-semibold text-white">Generate New Video</h2>
                <div className="mt-3 space-y-3">
                  <div className="flex flex-wrap gap-3">
                    <input
                      value={customTopic}
                      onChange={(e) => setCustomTopic(e.target.value)}
                      placeholder="Optional: Custom topic to research (leave blank to auto-pick trending India topic)"
                      className="min-w-[260px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-cyan-500"
                    />
                    <select
                      value={durationSec}
                      onChange={(e) => setDurationSec(Number(e.target.value))}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                      title="Target video length"
                    >
                      <option value={15}>15 sec</option>
                      <option value={30}>30 sec</option>
                      <option value={45}>45 sec</option>
                      <option value={60}>60 sec</option>
                    </select>
                  </div>
                  <div className="flex flex-wrap gap-3">
                    <select
                      value={lang}
                      onChange={(e) => setLang(e.target.value as "en" | "hi" | "hinglish")}
                      className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                    >
                      <option value="en">English</option>
                      <option value="hi">Hindi</option>
                      <option value="hinglish">Hinglish</option>
                    </select>
                    <input
                      value={userTake}
                      onChange={(e) => setUserTake(e.target.value)}
                      placeholder="Optional: Add my take..."
                      className="min-w-[220px] flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none focus:border-cyan-500"
                    />
                    <button
                      onClick={handleGenerate}
                      disabled={generating}
                      className="rounded-lg bg-cyan-500 px-5 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                    >
                      {generating ? "Starting..." : "Generate Now"}
                    </button>
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
                <h2 className="text-sm font-semibold text-white">Local Hardware</h2>
                {hw ? (
                  <div className="mt-2 space-y-1 text-xs text-slate-300">
                    <p>
                      {hw.os_name} • {hw.cpu_cores} cores • {hw.ram_total_gb} GB RAM
                    </p>
                    <p>Disk free: {hw.disk_free_gb} GB</p>
                    <p>
                      LLM: <span className="text-cyan-300">{hw.recommended_ollama_model}</span> • Whisper:{" "}
                      <span className="text-cyan-300">{hw.recommended_whisper_model}</span>
                    </p>
                    <p className="text-slate-400">
                      Visuals: {comfy?.mode || (hw.gpu.cuda_available ? "GPU ready" : "CPU motion graphics")}
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-slate-500">Detecting...</p>
                )}
              </div>
            </section>

            <section>
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-semibold text-white">Today & Recent Videos</h2>
                <div className="flex gap-2">
                  <button
                    onClick={handleApproveAll}
                    className="rounded-lg bg-emerald-500/20 px-3 py-1.5 text-xs font-semibold text-emerald-300 hover:bg-emerald-500/30"
                  >
                    Approve All
                  </button>
                  <button
                    onClick={refresh}
                    className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    Refresh
                  </button>
                </div>
              </div>

              {jobs.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-700 bg-slate-900/50 p-10 text-center text-sm text-slate-400">
                  No videos yet. Click <span className="text-cyan-300">Generate Now</span> to produce your first local 1080×1920 video.
                </div>
              ) : (
                <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
                  {jobs.map((job) => (
                    <article
                      key={job.job_id}
                      onClick={() => setSelectedJob(job.job_id)}
                      className="cursor-pointer rounded-xl border border-slate-800 bg-slate-900 p-4 transition hover:border-cyan-500/60"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="rounded bg-slate-800 px-2 py-0.5 text-[10px] font-semibold uppercase text-cyan-300">
                          {job.language} • {job.niche}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            job.approval_status === "approved"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : job.approval_status === "rejected"
                              ? "bg-rose-500/20 text-rose-300"
                              : "bg-amber-500/20 text-amber-300"
                          }`}
                        >
                          {job.approval_status}
                        </span>
                      </div>

                      <h3 className="mt-3 line-clamp-2 text-sm font-semibold text-white">
                        {job.title}
                      </h3>
                      <p className="mt-1 font-mono text-[11px] text-slate-500">{job.job_id}</p>

                      {job.quality_passed === false && (
                        <p className="mt-2 rounded border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-200">
                          Quality Gate Blocked
                        </p>
                      )}
                      {job.needs_manual_review && (
                        <p className="mt-2 rounded border border-amber-500/30 bg-amber-500/10 px-2 py-1 text-[11px] text-amber-200">
                          Review: {job.sensitivity_flags.join(", ")}
                        </p>
                      )}

                      <div className="mt-3 flex flex-wrap gap-1">
                        {STAGE_ORDER.map((stage) => {
                          const st = job.stages[stage]?.status || "pending";
                          const cls =
                            st === "completed"
                              ? "bg-emerald-500/20 text-emerald-300"
                              : st === "failed"
                              ? "bg-rose-500/20 text-rose-300"
                              : st === "running"
                              ? "bg-cyan-500/20 text-cyan-300"
                              : "bg-slate-800 text-slate-500";
                          return (
                            <span key={stage} className={`rounded px-1.5 py-0.5 text-[10px] ${cls}`}>
                              {stage}
                            </span>
                          );
                        })}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}

        {tab === "platforms" && (
          <div className="grid gap-6 lg:grid-cols-2">
            <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-5">
              <h2 className="text-base font-semibold text-white">Connected Official APIs</h2>
              {pubOverview?.youtube_audit_warning && (
                <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
                  {pubOverview.youtube_audit_warning}
                </div>
              )}
              <div className="space-y-2">
                {["youtube", "facebook", "instagram"].map((plat) => {
                  const st = pubOverview?.platforms?.[plat];
                  return (
                    <div key={plat} className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold uppercase text-white">{plat}</span>
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] uppercase ${
                            st?.configured
                              ? st.expired
                                ? "bg-rose-500/20 text-rose-300"
                                : "bg-emerald-500/20 text-emerald-300"
                              : "bg-slate-800 text-slate-400"
                          }`}
                        >
                          {st?.configured ? (st.expired ? "expired" : "configured") : "not configured"}
                        </span>
                      </div>
                      {st?.warning && <p className="mt-1 text-amber-200">{st.warning}</p>}
                    </div>
                  );
                })}
              </div>

              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs text-slate-300">
                <p className="font-semibold text-white">ComfyUI Visuals Status</p>
                <p className="mt-1">
                  Mode: <span className="text-cyan-300">{comfy?.mode || "checking..."}</span>
                </p>
              </div>
            </section>

            <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
              <h2 className="text-base font-semibold text-white">Save Encrypted OAuth Token</h2>
              <p className="mt-1 text-xs text-slate-400">
                Stored encrypted with Fernet in <code className="text-slate-200">data/secrets/oauth_tokens.enc</code>.
              </p>
              <form onSubmit={handleSaveToken} className="mt-4 space-y-3">
                <select
                  value={tokenPlatform}
                  onChange={(e) => setTokenPlatform(e.target.value as "youtube" | "facebook" | "instagram")}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                >
                  <option value="youtube">YouTube Data API v3</option>
                  <option value="facebook">Facebook Page Reels</option>
                  <option value="instagram">Instagram Professional Reels</option>
                </select>
                <input
                  value={accessToken}
                  onChange={(e) => setAccessToken(e.target.value)}
                  placeholder="OAuth access_token"
                  required
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
                {tokenPlatform !== "youtube" && (
                  <input
                    value={extraId}
                    onChange={(e) => setExtraId(e.target.value)}
                    placeholder={tokenPlatform === "facebook" ? "Facebook Page ID" : "Instagram User ID"}
                    required
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                  />
                )}
                <input
                  value={expiresAt}
                  onChange={(e) => setExpiresAt(e.target.value)}
                  placeholder="Optional expiry ISO (e.g. 2027-02-01T00:00:00Z)"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                />
                <button
                  type="submit"
                  disabled={savingToken}
                  className="w-full rounded-lg bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
                >
                  {savingToken ? "Encrypting & Saving..." : "Save Encrypted Credentials"}
                </button>
              </form>
            </section>
          </div>
        )}

        {tab === "analytics" && (
          <div className="space-y-4">
            <section className="rounded-xl border border-slate-800 bg-slate-900 p-5">
              <h2 className="text-base font-semibold text-white">Learning Loop Suggestions</h2>
              <p className="mt-1 text-xs text-slate-400">
                Total tracked posts: {analytics?.total_posts ?? 0} • Suggestions require your approval before changing config.
              </p>
              <ul className="mt-3 space-y-2 text-sm text-cyan-200">
                {(analytics?.suggestions || ["No metrics recorded yet."]).map((s, i) => (
                  <li key={i} className="rounded-lg border border-cyan-500/20 bg-cyan-500/5 px-3 py-2 text-xs">
                    {s}
                  </li>
                ))}
              </ul>
            </section>

            <section className="grid gap-4 md:grid-cols-2">
              {(
                [
                  ["By Topic Category", analytics?.by_category],
                  ["By Hook Style", analytics?.by_hook],
                  ["By Duration Bucket", analytics?.by_duration],
                  ["By Posting Hour", analytics?.by_posting_hour],
                ] as [string, Record<string, { posts: number; avg_views: number; avg_retention_pct: number }> | undefined][]
              ).map(([title, data]) => (
                <div key={String(title)} className="rounded-xl border border-slate-800 bg-slate-900 p-4">
                  <h3 className="text-sm font-semibold text-white">{title}</h3>
                  {data && Object.keys(data).length > 0 ? (
                    <div className="mt-2 space-y-1.5 text-xs">
                      {Object.entries(data).map(([k, v]) => (
                        <div key={k} className="flex justify-between rounded bg-slate-950 px-3 py-1.5 text-slate-300">
                          <span className="font-medium text-white">{k}</span>
                          <span>
                            {v.avg_views} views • {v.avg_retention_pct}% ret
                          </span>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="mt-2 text-xs text-slate-500">No data yet.</p>
                  )}
                </div>
              ))}
            </section>
          </div>
        )}
      </main>

      {selectedJob && (
        <JobDetailModal
          jobId={selectedJob}
          onClose={() => setSelectedJob(null)}
          onUpdated={refresh}
        />
      )}
    </div>
  );
}
