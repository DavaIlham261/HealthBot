// Bentuk data yang dikirim backend. Nama field sengaja sama persis dengan JSON-nya
// (snake_case), supaya tidak perlu diterjemahkan dan mudah dicocokkan dengan backend.

/** Sisa kuota harian pengunjung (GET /api/limits). */
export interface Limits {
  daily_limit: number;
  used: number;
  remaining: number;
  resets_at: string; // waktu ISO, misalnya "2026-12-25T00:00:00+07:00"
}

/** Satu percakapan di daftar samping (GET /api/sessions). */
export interface Session {
  id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
}

/** Pesan seperti yang disimpan di database (GET /api/sessions/{id}/messages). */
export interface MessageOut {
  id: string;
  role: string;
  content: string;
  sources: unknown[];
  model_id: string | null;
  created_at: string;
}

/** Pesan seperti yang ditampilkan di layar. Ini bentuk milik frontend sendiri. */
export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  /** Alamat artikel yang dipakai sebagai rujukan. */
  sources: string[];
  /** true selama jawaban masih mengalir masuk. */
  pending?: boolean;
  /** Terisi bila jawaban terhenti di tengah jalan. */
  error?: string;
}

/** Isi event "done" dari stream. */
export interface DonePayload {
  message_id: string;
  sources: string[];
  model_id: string | null;
  grounded: boolean;
  /** Sisa kuota; null untuk pemilik (tanpa kuota). */
  remaining: number | null;
}

// ── Mode pemilik ─────────────────────────────────────────────────────────────

/** Batas pemakaian demo untuk pengunjung anonim. */
export interface DemoLimits {
  visitor_daily_limit: number;
  global_daily_limit: number;
  messages_per_minute: number;
  new_visitors_per_hour_per_ip: number;
  max_sessions_per_visitor: number;
}

export interface ModelStatus {
  model_id: string;
  provider: string | null;
  model: string | null;
  enabled: boolean;
  /** Sisa detik "dihukum" setelah gagal (rate limit, error). 0 = siap dipakai. */
  cooldown_remaining_s: number;
}

export interface TraceSummary {
  hours: number;
  answered: number;
  errors: number;
  fallbacks: number;
  prompt_tokens: number;
  completion_tokens: number;
  avg_latency_ms: number | null;
  by_model: {
    model_id: string;
    count: number;
    prompt_tokens: number;
    completion_tokens: number;
    avg_latency_ms: number;
  }[];
}

export interface Overview {
  service_ready: boolean;
  limits: DemoLimits;
  limits_defaults: DemoLimits;
  usage_today: { messages: number; active_visitors: number };
  models: ModelStatus[];
  prompt: { active_id: number | null; versions: number };
  traces: TraceSummary;
}

export interface PromptVersion {
  id: number;
  content: string;
  is_active: boolean;
  created_at: string;
  created_by: string | null;
}

export interface PromptsResponse {
  /** Prompt bawaan di kode; dipakai bila tidak ada versi yang aktif. */
  default: string;
  versions: PromptVersion[];
}

export interface Trace {
  id: number;
  request_id: string | null;
  model_id: string | null;
  fallback_depth: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  timings_ms: Record<string, number>;
  error: string | null;
  created_at: string;
}
