// Pesan hasil aksi (berhasil / gagal) yang dipakai semua panel pemilik.

import { useState } from "react";
import { ApiError } from "../api";

export interface NoteState {
  kind: "ok" | "error";
  text: string;
}

/** Menyimpan satu pesan status. `fail(e)` mengubah error apa pun menjadi pesan yang ramah. */
export function useNote() {
  const [note, setNote] = useState<NoteState | null>(null);
  return {
    note,
    ok: (text: string) => setNote({ kind: "ok", text }),
    fail: (e: unknown) =>
      setNote({ kind: "error", text: e instanceof ApiError ? e.message : "Terjadi kesalahan yang tidak terduga." }),
    clear: () => setNote(null),
  };
}

export function Note({ note }: { note: NoteState | null }) {
  if (!note) return null;
  return (
    <p className="note" data-kind={note.kind} role={note.kind === "error" ? "alert" : "status"}>
      {note.text}
    </p>
  );
}
