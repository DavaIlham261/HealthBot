// "Hook" ini menyimpan seluruh keadaan (state) aplikasi chat dan aksi yang mengubahnya.
// Hook adalah fungsi React yang namanya diawali "use". Komponen tinggal memanggil
// useChat() lalu menampilkan hasilnya; semua logikanya terkumpul di satu tempat ini.

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, type ChatApi } from "./api";
import type { ChatMessage, Limits, MessageOut, Session } from "./types";

/** Mengambil pesan yang layak ditampilkan dari error apa pun. */
function messageOf(e: unknown): string {
  return e instanceof ApiError ? e.message : "Terjadi kesalahan yang tidak terduga.";
}

/** Mengubah pesan dari database menjadi bentuk yang dipakai layar. */
function toChatMessage(m: MessageOut): ChatMessage {
  return {
    id: m.id,
    role: m.role === "user" ? "user" : "assistant",
    content: m.content,
    sources: Array.isArray(m.sources) ? m.sources.filter((s): s is string => typeof s === "string") : [],
  };
}

/**
 * `api` menentukan jalur yang dipakai: visitorApi (pengunjung, ada kuota) atau
 * ownerChatApi (pemilik, tanpa kuota). Isi layarnya sama.
 */
export function useChat(api: ChatApi) {
  const [sessions, setSessions] = useState<Session[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [limits, setLimits] = useState<Limits | null>(null);
  const [busy, setBusy] = useState(false); // true selama menunggu jawaban
  const [error, setError] = useState<string | null>(null);

  // useRef = kotak penyimpan nilai yang TIDAK memicu render ulang bila berubah.
  // activeIdRef selalu berisi id sesi terkini, bahkan di dalam fungsi async yang
  // "membeku" pada nilai state lama.
  const activeIdRef = useRef<string | null>(null);
  // Penanda untuk membuang hasil pemuatan lama bila pengguna sudah pindah sesi.
  const loadToken = useRef(0);

  const refreshSessions = useCallback(async () => {
    try {
      setSessions(await api.listSessions());
    } catch {
      // Daftar samping boleh gagal diam-diam; chat tetap bisa dipakai.
    }
  }, [api]);

  const refreshLimits = useCallback(async () => {
    if (!api.getLimits) return; // pemilik tidak punya kuota
    try {
      setLimits(await api.getLimits());
    } catch {
      // Sama: indikator kuota tidak kritis.
    }
  }, [api]);

  // Dijalankan sekali saat halaman dibuka.
  useEffect(() => {
    void refreshSessions();
    void refreshLimits();
  }, [refreshSessions, refreshLimits]);

  const newChat = useCallback(() => {
    loadToken.current++;
    activeIdRef.current = null;
    setActiveId(null);
    setMessages([]);
    setError(null);
  }, []);

  const selectSession = useCallback(async (id: string) => {
    const token = ++loadToken.current;
    activeIdRef.current = id;
    setActiveId(id);
    setMessages([]);
    setError(null);
    try {
      const rows = await api.getMessages(id);
      if (token === loadToken.current) setMessages(rows.map(toChatMessage));
    } catch (e) {
      if (token === loadToken.current) setError(messageOf(e));
    }
  }, [api]);

  const removeSession = useCallback(
    async (id: string) => {
      try {
        await api.deleteSession(id);
        setSessions((list) => list.filter((s) => s.id !== id));
        if (activeIdRef.current === id) newChat();
      } catch (e) {
        setError(messageOf(e));
      }
    },
    [api, newChat],
  );

  const clearAllData = useCallback(async () => {
    if (!api.deleteMe) return;
    try {
      await api.deleteMe();
      newChat();
      setSessions([]);
      await refreshLimits();
    } catch (e) {
      setError(messageOf(e));
    }
  }, [api, newChat, refreshLimits]);

  /**
   * Mengirim pertanyaan. Mengembalikan true bila pertanyaan diterima server,
   * false bila ditolak (kuota habis, terlalu cepat, server mati, dll.); pemanggil
   * memakai ini untuk mengembalikan teks ke kotak ketik.
   */
  const send = useCallback(
    async (text: string): Promise<boolean> => {
      setError(null);
      setBusy(true);

      // Tampilkan pertanyaan dan jawaban kosong seketika, tanpa menunggu server.
      const stamp = Date.now();
      const userId = `local-user-${stamp}`;
      const draftId = `local-assistant-${stamp}`;
      setMessages((list) => [
        ...list,
        { id: userId, role: "user", content: text, sources: [] },
        { id: draftId, role: "assistant", content: "", sources: [], pending: true },
      ]);

      // Mengubah satu pesan di daftar tanpa menyentuh yang lain.
      const patch = (id: string, change: (m: ChatMessage) => ChatMessage) =>
        setMessages((list) => list.map((m) => (m.id === id ? change(m) : m)));

      let streamError: string | null = null;
      try {
        await api.streamChat(
          { session_id: activeIdRef.current, message: text },
          {
            onSession: (id) => {
              activeIdRef.current = id;
              setActiveId(id);
            },
            onDelta: (t) => patch(draftId, (m) => ({ ...m, content: m.content + t })),
            onDone: (d) => {
              patch(draftId, (m) => ({ ...m, id: d.message_id, sources: d.sources, pending: false }));
              const left = d.remaining; // null = pemilik, tidak ada kuota
              if (left !== null) {
                setLimits((prev) =>
                  prev ? { ...prev, remaining: left, used: prev.daily_limit - left } : prev,
                );
              }
            },
            onError: (_code, message) => {
              streamError = message;
            },
          },
        );
      } catch (e) {
        if (e instanceof ApiError && e.status > 0) {
          // Ditolak sebelum jawaban dimulai: batalkan tampilan sementara tadi.
          setMessages((list) => list.filter((m) => m.id !== userId && m.id !== draftId));
          setError(e.message);
          setBusy(false);
          void refreshLimits();
          return false;
        }
        // Koneksi putus di tengah jalan: simpan potongan jawaban yang sudah masuk.
        streamError = messageOf(e);
      }

      if (streamError) {
        const reason = streamError;
        patch(draftId, (m) => ({ ...m, pending: false, error: reason }));
        void refreshLimits(); // kuota dikembalikan bila semua penyedia LLM gagal
      }
      setBusy(false);
      void refreshSessions(); // judul percakapan baru muncul di daftar
      return true;
    },
    [api, refreshLimits, refreshSessions],
  );

  return {
    sessions,
    activeId,
    messages,
    limits,
    busy,
    error,
    dismissError: () => setError(null),
    newChat,
    selectSession,
    removeSession,
    clearAllData,
    /** true bila jalur ini punya fitur "hapus semua data saya" (hanya pengunjung). */
    canClearAll: api.deleteMe !== undefined,
    send,
  };
}

export type Chat = ReturnType<typeof useChat>;
