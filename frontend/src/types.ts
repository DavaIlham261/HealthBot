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
  remaining: number;
}
