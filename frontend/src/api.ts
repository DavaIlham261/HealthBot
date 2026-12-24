// Semua komunikasi dengan backend ada di file ini.
// Komponen React tidak memanggil fetch() sendiri; mereka memakai fungsi-fungsi di sini.

import type { DonePayload, Limits, MessageOut, Session } from "./types";

/**
 * Error dari backend. Backend selalu membalas error dengan bentuk
 *   { "error": { "code": "quota_exceeded", "message": "..." } }
 * `message` sudah berbahasa Indonesia dan boleh langsung ditampilkan ke pengguna.
 */
export class ApiError extends Error {
  code: string;
  status: number;
  retryAfter: number | null;

  constructor(code: string, message: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.code = code;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

/** Mengubah respons HTTP yang gagal menjadi ApiError. */
async function toApiError(res: Response): Promise<ApiError> {
  const retry = Number(res.headers.get("Retry-After"));
  const retryAfter = Number.isFinite(retry) && retry > 0 ? retry : null;
  try {
    const body = await res.json();
    if (body?.error?.message) {
      return new ApiError(body.error.code ?? "error", body.error.message, res.status, retryAfter);
    }
  } catch {
    // Isinya bukan JSON (misalnya halaman error dari proxy). Pakai pesan umum di bawah.
  }
  const message =
    res.status >= 500
      ? "Server sedang bermasalah. Coba lagi beberapa saat lagi."
      : "Permintaan tidak dapat diproses.";
  return new ApiError("http_" + res.status, message, res.status, retryAfter);
}

/** fetch biasa yang mengembalikan JSON, atau melempar ApiError bila gagal. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError("network", "Tidak dapat terhubung ke server. Periksa koneksi internetmu.", 0);
  }
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const getLimits = () => request<Limits>("/api/limits");
export const listSessions = () => request<Session[]>("/api/sessions");
export const getMessages = (id: string) => request<MessageOut[]>(`/api/sessions/${id}/messages`);
export const deleteSession = (id: string) => request<void>(`/api/sessions/${id}`, { method: "DELETE" });
export const deleteMe = () => request<void>("/api/me", { method: "DELETE" });

// ── Streaming ────────────────────────────────────────────────────────────────
//
// Jawaban dikirim sebagai Server-Sent Events (SSE): satu respons HTTP yang tetap
// terbuka, berisi potongan teks seperti ini:
//
//   event: delta
//   data: {"text": "Demam berdarah "}
//
// Setiap event diakhiri satu baris kosong. EventSource bawaan browser hanya bisa
// GET, sedangkan kita perlu POST (mengirim pesan), jadi kita membacanya sendiri
// dari fetch().

export interface StreamHandlers {
  onSession: (sessionId: string) => void;
  onDelta: (text: string) => void;
  onDone: (payload: DonePayload) => void;
  onError: (code: string, message: string) => void;
}

export async function streamChat(
  body: { session_id: string | null; message: string },
  on: StreamHandlers,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch("/api/chat/stream", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError("network", "Tidak dapat terhubung ke server. Periksa koneksi internetmu.", 0);
  }
  // Penolakan (kuota habis, terlalu cepat, dll.) datang sebagai HTTP 4xx biasa,
  // sebelum stream dibuka.
  if (!res.ok || !res.body) throw await toApiError(res);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false; // true bila kita sudah menerima event "done" atau "error"

  const handle = (raw: string) => {
    let event = "message";
    let data = "";
    for (const line of raw.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data += line.slice(5).trim();
    }
    if (!data) return;
    const payload = JSON.parse(data);
    switch (event) {
      case "session":
        on.onSession(payload.session_id);
        break;
      case "delta":
        on.onDelta(payload.text);
        break;
      case "done":
        finished = true;
        on.onDone(payload);
        break;
      case "error":
        finished = true;
        on.onError(payload.code, payload.message);
        break;
    }
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    // Satu event lengkap = teks sampai baris kosong ("\n\n").
    let end: number;
    while ((end = buffer.indexOf("\n\n")) !== -1) {
      handle(buffer.slice(0, end));
      buffer = buffer.slice(end + 2);
    }
  }

  if (!finished) {
    // Koneksi putus sebelum backend sempat menutup jawaban.
    throw new ApiError("stream_interrupted", "Koneksi terputus sebelum jawaban selesai.", 0);
  }
}
