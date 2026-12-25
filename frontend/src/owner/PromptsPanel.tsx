// Versi system prompt. Mengubah prompt = menambah versi baru; yang lama tidak pernah hilang,
// jadi bisa kembali (rollback) kapan saja. Tanpa versi aktif, sistem memakai prompt bawaan di kode.

import { useCallback, useEffect, useState } from "react";
import { ownerApi } from "../ownerApi";
import type { PromptsResponse } from "../types";
import { formatDateTime } from "../utils";
import { Note, useNote } from "./Note";
import { Panel } from "./OverviewPanel";

const MIN_CHARS = 20;
const MAX_CHARS = 20_000;

export default function PromptsPanel() {
  const [data, setData] = useState<PromptsResponse | null>(null);
  const [draft, setDraft] = useState("");
  const [activate, setActivate] = useState(true);
  const [busy, setBusy] = useState(false);
  const { note, ok, fail, clear } = useNote();

  // `resetEditor`: isi editor dengan versi aktif (atau bawaan). Dipakai saat pertama dibuka.
  const load = useCallback(async (resetEditor: boolean) => {
    try {
      const r = await ownerApi.prompts();
      setData(r);
      if (resetEditor) setDraft((r.versions.find((v) => v.is_active) ?? { content: r.default }).content);
    } catch (e) {
      fail(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void load(true);
  }, [load]);

  if (!data) return <Panel title="Prompt"><Note note={note} />{!note && <p className="muted">Memuat…</p>}</Panel>;

  const active = data.versions.find((v) => v.is_active) ?? null;
  const length = draft.trim().length;
  const valid = length >= MIN_CHARS && length <= MAX_CHARS;

  // Membungkus aksi: tampilkan status sibuk, tangkap error, lalu muat ulang daftar versi.
  const run = async (action: () => Promise<void>, success: string) => {
    setBusy(true);
    clear();
    try {
      await action();
      ok(success);
      await load(false);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Prompt">
      <p className="lead">
        Sekarang memakai: <strong>{active ? `versi #${active.id}` : "prompt bawaan (dari kode)"}</strong>. Berlaku untuk
        pengunjung dan chat-mu, mulai pertanyaan berikutnya.
      </p>

      <div className="field">
        <label htmlFor="prompt-editor">Isi prompt</label>
        <textarea
          id="prompt-editor"
          className="editor"
          rows={14}
          value={draft}
          spellCheck={false}
          onChange={(e) => setDraft(e.target.value)}
        />
        <p className="small muted" data-over={length > MAX_CHARS}>
          {length.toLocaleString("id-ID")} dari {MAX_CHARS.toLocaleString("id-ID")} karakter (minimal {MIN_CHARS}).
          Konteks artikel dan pertanyaan ditambahkan otomatis oleh sistem; jangan menulis placeholder.
        </p>
      </div>

      <div className="actions">
        <button
          className="btn-primary"
          disabled={busy || !valid}
          onClick={() =>
            void run(
              async () => {
                await ownerApi.createPrompt(draft.trim(), activate);
              },
              activate ? "Versi baru disimpan dan diaktifkan." : "Versi baru disimpan (belum aktif).",
            )
          }
        >
          Simpan sebagai versi baru
        </button>
        <label className="check">
          <input type="checkbox" checked={activate} onChange={(e) => setActivate(e.target.checked)} />
          Langsung aktifkan
        </label>
        <button className="btn-secondary" disabled={busy} onClick={() => setDraft(data.default)}>
          Muat prompt bawaan ke editor
        </button>
        {active && (
          <button
            className="btn-secondary"
            disabled={busy}
            onClick={() => {
              if (window.confirm("Berhenti memakai versi kustom dan kembali ke prompt bawaan?")) {
                void run(() => ownerApi.resetPrompt(), "Kembali memakai prompt bawaan.");
              }
            }}
          >
            Pakai prompt bawaan
          </button>
        )}
      </div>
      <Note note={note} />

      <section>
        <h3>Riwayat versi</h3>
        {data.versions.length === 0 ? (
          <p className="muted">Belum ada versi kustom.</p>
        ) : (
          <ul className="versions">
            {data.versions.map((v) => (
              <li key={v.id} data-active={v.is_active}>
                <div className="version-head">
                  <strong>Versi #{v.id}</strong>
                  {v.is_active && <span className="badge">aktif</span>}
                  <span className="small muted">
                    {formatDateTime(v.created_at)}
                    {v.created_by ? ` · ${v.created_by}` : ""}
                  </span>
                </div>
                <p className="version-preview">{v.content}</p>
                <div className="actions">
                  <button className="btn-secondary" disabled={busy} onClick={() => setDraft(v.content)}>
                    Muat ke editor
                  </button>
                  {!v.is_active && (
                    <button
                      className="btn-secondary"
                      disabled={busy}
                      onClick={() => void run(async () => void (await ownerApi.activatePrompt(v.id)), `Versi #${v.id} diaktifkan.`)}
                    >
                      Aktifkan
                    </button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </Panel>
  );
}
