"use client";

import { useEffect, useState } from "react";
import { api, JobDetail, QualityReport } from "@/lib/api";

interface Props {
  jobId: string;
  onClose: () => void;
  onUpdated: () => void;
}

export function JobDetailModal({ jobId, onClose, onUpdated }: Props) {
  const [detail, setDetail] = useState<JobDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [hookIndex, setHookIndex] = useState(0);
  const [userTake, setUserTake] = useState("");
  const [description, setDescription] = useState("");
  const [hashtags, setHashtags] = useState("");
  const [note, setNote] = useState("");
  const [syntheticFlag, setSyntheticFlag] = useState(true);
  const [qualityReport, setQualityReport] = useState<QualityReport | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .jobDetail(jobId)
      .then((d) => {
        if (!active) return;
        setDetail(d);
        setTitle(d.script?.title || d.topic_title || "");
        setHookIndex(d.script?.selected_hook_index ?? 0);
        setUserTake(d.script?.user_take || "");
        setDescription(d.script?.description || "");
        setHashtags((d.script?.hashtags || []).join(" "));
        setNote(d.approval_note || "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load job"))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [jobId]);

  async function saveScript() {
    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      await api.updateScript(jobId, {
        title,
        selected_hook_index: hookIndex,
        user_take: userTake,
        description,
        hashtags: hashtags
          .split(/[\s,]+/)
          .map((x) => x.trim())
          .filter(Boolean),
      });
      setFeedback("Script saved. Status reset to pending review.");
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function runQuality() {
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      const rep = await api.qualityCheck(jobId, false);
      setQualityReport(rep);
      setFeedback(rep.passed ? "Quality Gate passed." : "Quality Gate blocked this video.");
      const fresh = await api.jobDetail(jobId);
      setDetail(fresh);
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Quality check failed");
    } finally {
      setSaving(false);
    }
  }

  async function handleApproveAndUpload() {
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      await api.approveAndUpload(jobId, { note, contains_synthetic_media: syntheticFlag });
      setFeedback("Approved and processed platform uploads.");
      const fresh = await api.jobDetail(jobId);
      setDetail(fresh);
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Approve & upload failed");
    } finally {
      setSaving(false);
    }
  }

  async function handleRetryPlatform(platform: string) {
    setSaving(true);
    setError(null);
    try {
      await api.retryPlatform(jobId, platform);
      const fresh = await api.jobDetail(jobId);
      setDetail(fresh);
      setFeedback(`Retried ${platform}.`);
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : `Retry failed for ${platform}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleDecision(kind: "approve" | "reject") {
    setSaving(true);
    setFeedback(null);
    setError(null);
    try {
      if (kind === "approve") {
        await api.approve(jobId, note);
        setFeedback("Video approved.");
      } else {
        await api.reject(jobId, note);
        setFeedback("Video rejected.");
      }
      const fresh = await api.jobDetail(jobId);
      setDetail(fresh);
      onUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="max-h-[92vh] w-full max-w-6xl overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 shadow-2xl">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-800 bg-slate-900/95 px-6 py-4">
          <div>
            <p className="text-xs font-mono text-slate-400">{jobId}</p>
            <h2 className="text-lg font-semibold text-white">
              {detail?.topic_title || "Loading job..."}
            </h2>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg border border-slate-700 px-3 py-1.5 text-sm text-slate-300 hover:bg-slate-800"
          >
            Close
          </button>
        </div>

        {loading ? (
          <div className="p-10 text-center text-slate-400">Loading job details...</div>
        ) : (
          <div className="grid gap-6 p-6 lg:grid-cols-12">
            {/* Left: Video Preview + Downloads */}
            <div className="space-y-4 lg:col-span-4">
              <div className="overflow-hidden rounded-xl border border-slate-800 bg-black">
                {detail?.has_video ? (
                  <video
                    controls
                    src={api.mediaUrl(jobId, "video")}
                    poster={detail.has_cover ? api.mediaUrl(jobId, "cover") : undefined}
                    className="aspect-[9/16] w-full object-contain"
                  />
                ) : detail?.has_cover ? (
                  <img
                    src={api.mediaUrl(jobId, "cover")}
                    alt="Cover preview"
                    className="aspect-[9/16] w-full object-cover"
                  />
                ) : (
                  <div className="flex aspect-[9/16] items-center justify-center p-6 text-center text-sm text-slate-500">
                    No rendered video yet
                  </div>
                )}
              </div>

              {detail?.has_video && (
                <div className="flex flex-wrap gap-2">
                  <a
                    href={api.mediaUrl(jobId, "video")}
                    download
                    className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
                  >
                    Download MP4
                  </a>
                  <a
                    href={api.mediaUrl(jobId, "srt")}
                    download
                    className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
                  >
                    SRT
                  </a>
                  <a
                    href={api.mediaUrl(jobId, "ass")}
                    download
                    className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
                  >
                    ASS
                  </a>
                </div>
              )}

              {detail?.needs_manual_review && (
                <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
                  <p className="font-semibold">Manual Review Required</p>
                  <p className="mt-1">
                    Sensitivity flags: {detail.sensitivity_flags.join(", ")}
                  </p>
                </div>
              )}
            </div>

            {/* Right: Script Editor + Sources + Approval */}
            <div className="space-y-5 lg:col-span-8">
              {error && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm text-rose-300">
                  {error}
                </div>
              )}
              {feedback && (
                <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2 text-sm text-emerald-300">
                  {feedback}
                </div>
              )}

              {detail?.script ? (
                <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                  <h3 className="text-sm font-semibold text-white">Script & Metadata Editor</h3>

                  <div>
                    <label className="mb-1 block text-xs text-slate-400">Title</label>
                    <input
                      value={title}
                      onChange={(e) => setTitle(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white outline-none focus:border-cyan-500"
                    />
                  </div>

                  {detail.script.hook_options.length > 0 && (
                    <div>
                      <label className="mb-1.5 block text-xs text-slate-400">
                        Pick Hook Option (3 generated)
                      </label>
                      <div className="space-y-2">
                        {detail.script.hook_options.map((hook, idx) => (
                          <button
                            key={idx}
                            type="button"
                            onClick={() => setHookIndex(idx)}
                            className={`w-full rounded-lg border px-3 py-2 text-left text-xs transition ${
                              hookIndex === idx
                                ? "border-cyan-500 bg-cyan-500/10 text-cyan-200"
                                : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500"
                            }`}
                          >
                            <span className="mr-2 font-semibold">Hook {idx + 1}:</span>
                            {hook}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div>
                    <label className="mb-1 block text-xs text-slate-400">
                      Add My Take (woven into narration)
                    </label>
                    <textarea
                      rows={2}
                      value={userTake}
                      onChange={(e) => setUserTake(e.target.value)}
                      placeholder="Add your own commentary or opinion..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-white outline-none focus:border-cyan-500"
                    />
                  </div>

                  <div className="grid gap-3 md:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs text-slate-400">Description</label>
                      <textarea
                        rows={2}
                        value={description}
                        onChange={(e) => setDescription(e.target.value)}
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white outline-none focus:border-cyan-500"
                      />
                    </div>
                    <div>
                      <label className="mb-1 block text-xs text-slate-400">Hashtags</label>
                      <textarea
                        rows={2}
                        value={hashtags}
                        onChange={(e) => setHashtags(e.target.value)}
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white outline-none focus:border-cyan-500"
                      />
                    </div>
                  </div>

                  <button
                    onClick={saveScript}
                    disabled={saving}
                    className="rounded-lg bg-slate-100 px-4 py-2 text-xs font-semibold text-slate-900 hover:bg-white disabled:opacity-50"
                  >
                    {saving ? "Saving..." : "Save Script Changes"}
                  </button>
                </div>
              ) : (
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 text-sm text-slate-400">
                  Script not generated yet for this job.
                </div>
              )}

              {/* Verified Sources */}
              {detail?.research && (
                <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                  <h3 className="text-sm font-semibold text-white">
                    Research & Verified Citations
                  </h3>
                  <p className="mt-1 text-xs text-slate-300">{detail.research.summary}</p>
                  <ul className="mt-3 space-y-2">
                    {(detail.research.verified_facts || []).map((fact, idx) => (
                      <li key={idx} className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-2.5 text-xs">
                        <span className="font-medium text-emerald-300">Confirmed:</span>{" "}
                        <span className="text-slate-200">{fact.claim}</span>
                        <div className="mt-1 flex flex-wrap gap-2">
                          {fact.source_urls.map((u) => (
                            <a
                              key={u}
                              href={u}
                              target="_blank"
                              rel="noreferrer"
                              className="truncate text-cyan-400 underline"
                            >
                              {u}
                            </a>
                          ))}
                        </div>
                      </li>
                    ))}
                  </ul>
                  {(detail.research.unverified_claims || []).length > 0 && (
                    <div className="mt-3 rounded-lg border border-amber-500/20 bg-amber-500/5 p-2.5 text-xs text-amber-200">
                      <p className="font-semibold">Unverified (excluded from facts):</p>
                      <ul className="mt-1 list-disc pl-4">
                        {detail.research.unverified_claims!.map((c, i) => (
                          <li key={i}>{c}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {/* Quality Gate */}
              <div className="space-y-2 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">Quality Gate</h3>
                  <button
                    onClick={runQuality}
                    disabled={saving}
                    className="rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-300 hover:bg-cyan-500/20"
                  >
                    Run Quality Gate
                  </button>
                </div>
                {qualityReport ? (
                  <div className="space-y-1.5 text-xs">
                    {qualityReport.checks.map((c) => (
                      <div key={c.code} className="flex items-start gap-2">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                            c.passed
                              ? "bg-emerald-500/20 text-emerald-300"
                              : c.severity === "review"
                              ? "bg-amber-500/20 text-amber-300"
                              : "bg-rose-500/20 text-rose-300"
                          }`}
                        >
                          {c.passed ? "OK" : c.severity}
                        </span>
                        <span className="text-slate-300">{c.message}</span>
                      </div>
                    ))}
                  </div>
                ) : detail?.quality_passed === false ? (
                  <p className="text-xs text-rose-300">
                    Blocked: {(detail.quality_blocked_reasons || []).join("; ")}
                  </p>
                ) : (
                  <p className="text-xs text-slate-400">
                    Checks citations, 2-source news rule, 30-day similarity, licenses, audio levels, subtitles, and resolution.
                  </p>
                )}
              </div>

              {/* Approval & One-Click Upload */}
              <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-950/60 p-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-white">Approval & One-Click Upload</h3>
                  <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-xs uppercase text-slate-300">
                    Current: {detail?.approval_status || "pending"}
                  </span>
                </div>
                <label className="flex items-center gap-2 text-xs text-slate-300">
                  <input
                    type="checkbox"
                    checked={syntheticFlag}
                    onChange={(e) => setSyntheticFlag(e.target.checked)}
                    className="rounded border-slate-600 bg-slate-900"
                  />
                  Mark YouTube altered/synthetic media disclosure (containsSyntheticMedia)
                </label>
                <input
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  placeholder="Optional reviewer note..."
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-white outline-none focus:border-cyan-500"
                />
                <div className="flex flex-wrap gap-3">
                  <button
                    onClick={handleApproveAndUpload}
                    disabled={saving || !detail?.has_video}
                    className="rounded-lg bg-cyan-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-cyan-400 disabled:opacity-40"
                  >
                    Approve & Upload
                  </button>
                  <button
                    onClick={() => handleDecision("approve")}
                    disabled={saving || !detail?.has_video}
                    className="rounded-lg bg-emerald-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40"
                  >
                    Approve Only
                  </button>
                  <button
                    onClick={() => handleDecision("reject")}
                    disabled={saving}
                    className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-semibold text-rose-300 hover:bg-rose-500/20 disabled:opacity-40"
                  >
                    Reject
                  </button>
                </div>

                {detail?.publish_records && Object.keys(detail.publish_records).length > 0 && (
                  <div className="mt-2 space-y-2 border-t border-slate-800 pt-3">
                    <p className="text-xs font-semibold text-slate-300">Platform Status</p>
                    {Object.entries(detail.publish_records).map(([plat, rec]) => (
                      <div key={plat} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-900 px-3 py-2 text-xs">
                        <div>
                          <span className="font-semibold uppercase text-white">{plat}</span>{" "}
                          <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-cyan-300">
                            {rec.status}
                          </span>
                          {rec.post_id && <span className="ml-2 text-emerald-300">ID: {rec.post_id}</span>}
                          {rec.error && <span className="ml-2 text-rose-300">{rec.error}</span>}
                        </div>
                        {rec.status !== "published" && (
                          <button
                            onClick={() => handleRetryPlatform(plat)}
                            disabled={saving}
                            className="rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 text-[11px] text-amber-200 hover:bg-amber-500/20"
                          >
                            Retry
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
