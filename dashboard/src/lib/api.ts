export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE?.replace(/\/$/, "") || "http://127.0.0.1:8000";

export interface StageRecord {
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  artifact_path?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  error?: string | null;
}

export interface JobSummary {
  job_id: string;
  topic_id?: string | null;
  topic_title: string;
  title: string;
  language: "en" | "hi" | "hinglish";
  niche: string;
  template_id: string;
  created_at: string;
  updated_at: string;
  approval_status: "pending" | "approved" | "rejected";
  approval_note: string;
  approved_at?: string | null;
  has_video: boolean;
  has_cover: boolean;
  duration_sec?: number | null;
  file_size_bytes: number;
  sensitivity_flags: string[];
  needs_manual_review: boolean;
  stages: Record<string, StageRecord>;
  failed_stages: string[];
  hashtags: string[];
  quality_passed?: boolean | null;
  quality_blocked_reasons?: string[];
  publish_records?: Record<
    string,
    { platform: string; status: string; post_id?: string | null; post_url?: string | null; error?: string | null; warning?: string | null; attempts?: number }
  >;
}

export interface QualityReport {
  job_id: string;
  passed: boolean;
  blocked_reasons: string[];
  manual_review_reasons: string[];
  checks: { code: string; passed: boolean; severity: string; message: string }[];
}

export interface PublishOverview {
  platforms: Record<string, { platform: string; configured: boolean; expired?: boolean; expires_at?: string | null; warning?: string | null }>;
  youtube_audit_warning: string;
}

export interface AnalyticsSummary {
  total_posts: number;
  by_category: Record<string, { posts: number; avg_views: number; avg_retention_pct: number; avg_likes: number; avg_shares: number }>;
  by_hook: Record<string, { posts: number; avg_views: number; avg_retention_pct: number }>;
  by_duration: Record<string, { posts: number; avg_views: number; avg_retention_pct: number }>;
  by_posting_hour: Record<string, { posts: number; avg_views: number; avg_retention_pct: number }>;
  suggestions: string[];
}

export interface DashboardStats {
  total_jobs: number;
  topics_discovered: number;
  research_completed: number;
  scripts_generated: number;
  videos_rendered: number;
  awaiting_approval: number;
  approved: number;
  rejected: number;
  failed_jobs: number;
}

export interface HardwareProfile {
  os_name: string;
  cpu_cores: number;
  ram_total_gb: number;
  ram_available_gb: number;
  disk_free_gb: number;
  low_resource_mode: boolean;
  recommended_ollama_model: string;
  recommended_whisper_model: string;
  gpu: { vendor: string; name: string; vram_gb: number; cuda_available: boolean };
}

export interface ScriptScene {
  index: number;
  label: string;
  narration: string;
  visual_prompt: string;
  on_screen_text: string;
  estimated_duration_sec?: number;
}

export interface JobDetail extends JobSummary {
  discover?: {
    title: string;
    summary?: string;
    sources?: { title: string; url: string; source_name: string; published_at?: string }[];
    sensitivity_flags?: string[];
  } | null;
  research?: {
    summary: string;
    verified_facts?: { claim: string; status: string; source_urls: string[] }[];
    unverified_claims?: string[];
    citations?: { title: string; url: string; source_name: string }[];
    model_used?: string;
  } | null;
  script?: {
    title: string;
    hook_options: string[];
    selected_hook_index: number;
    scenes: ScriptScene[];
    full_narration: string;
    user_take: string;
    engagement_question: string;
    description: string;
    hashtags: string[];
    estimated_duration_sec: number;
    word_count: number;
  } | null;
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init.headers || {}),
    },
  });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      msg = data.detail || msg;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => apiFetch<{ username: string }>("/api/auth/me"),
  login: (username: string, password: string) =>
    apiFetch<{ username: string; token: string }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  logout: () => apiFetch<{ status: string }>("/api/auth/logout", { method: "POST" }),
  stats: () => apiFetch<DashboardStats>("/api/stats"),
  hardware: () => apiFetch<HardwareProfile>("/api/hardware"),
  jobs: () => apiFetch<{ jobs: JobSummary[] }>("/api/jobs"),
  jobDetail: (id: string) => apiFetch<JobDetail>(`/api/jobs/${id}`),
  generate: (payload: {
    language: "en" | "hi" | "hinglish";
    topic_index: number;
    user_take: string;
    custom_topic?: string;
    target_duration_sec?: number;
  }) =>
    apiFetch<{ job_id: string; status: string }>("/api/jobs/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateScript: (id: string, payload: Record<string, unknown>) =>
    apiFetch<{ status: string; script: JobDetail["script"] }>(`/api/jobs/${id}/script`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  approve: (id: string, note = "") =>
    apiFetch<{ job_id: string; approval_status: string }>(`/api/jobs/${id}/approve`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  reject: (id: string, note = "") =>
    apiFetch<{ job_id: string; approval_status: string }>(`/api/jobs/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  qualityCheck: (id: string, allowShort = false) =>
    apiFetch<QualityReport>(`/api/jobs/${id}/quality-check?allow_short_smoke=${allowShort}`, {
      method: "POST",
    }),
  approveAndUpload: (id: string, payload: { note?: string; contains_synthetic_media: boolean; platforms?: string[] }) =>
    apiFetch<{ job_id: string; approval_status: string; publish_records: Record<string, unknown> }>(
      `/api/jobs/${id}/approve-and-upload`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  retryPlatform: (id: string, platform: string) =>
    apiFetch<{ job_id: string; platform: string; publish_records: Record<string, unknown> }>(
      `/api/jobs/${id}/retry-platform/${platform}`,
      { method: "POST" }
    ),
  approveAll: () => apiFetch<{ approved: string[]; blocked: { job_id: string; reasons: string[] }[] }>("/api/jobs/approve-all", { method: "POST" }),
  publishStatus: () => apiFetch<PublishOverview>("/api/publish/status"),
  savePlatformToken: (platform: string, payload: Record<string, unknown>) =>
    apiFetch<Record<string, unknown>>(`/api/publish/tokens/${platform}`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  analyticsSummary: () => apiFetch<AnalyticsSummary>("/api/analytics/summary"),
  comfyStatus: () => apiFetch<{ available: boolean; cuda_available: boolean; mode: string }>("/api/comfyui/status"),
  mediaUrl: (id: string, kind: "video" | "cover" | "srt" | "ass" | "metadata") =>
    `${API_BASE}/api/jobs/${id}/media/${kind}`,
  dailyZipUrl: () => `${API_BASE}/api/export/daily-zip`,
};
