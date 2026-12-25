// Area percakapan: daftar pesan, pesan kesalahan, dan kotak ketik.

import { useEffect, useRef } from "react";
import type { ChatMessage, Limits } from "../types";
import Composer from "./Composer";
import Message from "./Message";

interface Props {
  title: string;
  /** Id percakapan yang terbuka (null = percakapan baru). Berubah saat pengguna pindah. */
  sessionKey: string | null;
  messages: ChatMessage[];
  busy: boolean;
  error: string | null;
  limits: Limits | null;
  onSend: (text: string) => Promise<boolean>;
  onDismissError: () => void;
  onOpenMenu: () => void;
}

const EXAMPLES = [
  "Apa penyebab demam berdarah?",
  "Bagaimana cara mengatasi sakit maag yang kambuh?",
  "Apa saja gejala awal diabetes?",
];

export default function ChatView(props: Props) {
  const { messages, busy, error, limits } = props;
  const scroller = useRef<HTMLDivElement>(null);
  // Bila pengguna menggulir ke atas untuk membaca, jangan paksa kembali ke bawah.
  const stickToBottom = useRef(true);

  const onScroll = () => {
    const el = scroller.current;
    if (el) stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  };

  // Pindah percakapan atau kirim pertanyaan baru: selalu turun ke pesan terbaru.
  useEffect(() => {
    stickToBottom.current = true;
  }, [props.sessionKey]);
  useEffect(() => {
    if (messages[messages.length - 1]?.role === "user") stickToBottom.current = true;
  }, [messages]);

  // Setiap kali pesan berubah (termasuk tiap potongan jawaban), geser ke bawah.
  useEffect(() => {
    const el = scroller.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  const outOfQuota = limits !== null && limits.remaining <= 0;

  return (
    <main className="chat">
      <header className="topbar">
        <button className="icon-btn menu-btn" onClick={props.onOpenMenu} aria-label="Buka daftar percakapan">
          <svg viewBox="0 0 20 20" width="20" height="20" aria-hidden="true">
            <path d="M3 5h14M3 10h14M3 15h14" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
        </button>
        <span className="topbar-title">{props.title}</span>
      </header>

      <div className="scroller" ref={scroller} onScroll={onScroll}>
        <div className="column">
          {messages.length === 0 ? (
            <section className="empty">
              <h1>Tanya seputar kesehatan</h1>
              <p>Jawaban disusun dari artikel Alodokter dan disertai tautan ke sumbernya, jadi bisa kamu periksa sendiri.</p>
              <ul className="examples">
                {EXAMPLES.map((q) => (
                  <li key={q}>
                    <button disabled={busy || outOfQuota} onClick={() => void props.onSend(q)}>
                      {q}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <ol className="messages" aria-live="polite">
              {messages.map((m) => (
                <li key={m.id}>
                  <Message message={m} />
                </li>
              ))}
            </ol>
          )}
        </div>
      </div>

      <div className="dock">
        <div className="column">
          {error && (
            <div className="alert" role="alert">
              <span>{error}</span>
              <button className="icon-btn" onClick={props.onDismissError} aria-label="Tutup pesan">
                ×
              </button>
            </div>
          )}
          {outOfQuota && !error && (
            <div className="alert" role="status">
              <span>Pertanyaan hari ini sudah habis. Kuota kembali besok.</span>
            </div>
          )}
          <Composer busy={busy} disabled={outOfQuota} onSend={props.onSend} />
          <p className="disclaimer">
            Informasi umum, bukan diagnosis. Untuk keluhan yang serius atau mendesak, hubungi dokter atau layanan darurat.
          </p>
        </div>
      </div>
    </main>
  );
}
