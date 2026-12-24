// Kotak ketik. Enter mengirim, Shift+Enter membuat baris baru.

import { useEffect, useRef, useState } from "react";

// Harus sama dengan MAX_MESSAGE_CHARS di backend (app/chat/schemas.py).
const MAX_CHARS = 1000;

interface Props {
  busy: boolean;
  disabled: boolean;
  onSend: (text: string) => Promise<boolean>;
}

export default function Composer({ busy, disabled, onSend }: Props) {
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);

  // Tinggi kotak mengikuti isinya (sampai batas yang diatur di CSS).
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${el.scrollHeight}px`;
  }, [text]);

  const trimmed = text.trim();
  const canSend = trimmed.length > 0 && !busy && !disabled;

  const submit = async () => {
    if (!canSend) return;
    setText(""); // kosongkan seketika supaya terasa responsif
    const accepted = await onSend(trimmed);
    if (!accepted) setText(trimmed); // ditolak server: kembalikan teksnya agar tidak hilang
  };

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <label htmlFor="pertanyaan" className="sr-only">
        Pertanyaanmu
      </label>
      <textarea
        id="pertanyaan"
        ref={box}
        rows={1}
        value={text}
        maxLength={MAX_CHARS}
        placeholder="Tulis pertanyaanmu"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          // isComposing: jangan kirim saat pengguna masih memilih huruf lewat IME.
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            void submit();
          }
        }}
      />
      {text.length > MAX_CHARS * 0.8 && (
        <span className="counter" aria-live="polite">
          {text.length}/{MAX_CHARS}
        </span>
      )}
      <button className="btn-primary send" type="submit" disabled={!canSend}>
        {busy ? "Menjawab" : "Kirim"}
      </button>
    </form>
  );
}
