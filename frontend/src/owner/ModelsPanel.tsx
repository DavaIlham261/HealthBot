// Urutan prioritas model LLM dan status aktif. Router mencoba model dari atas ke bawah dan
// pindah ke berikutnya bila model gagal atau sedang "dihukum" (cooldown) setelah error.

import { useCallback, useEffect, useState } from "react";
import { ownerApi } from "../ownerApi";
import type { ModelStatus } from "../types";
import { Note, useNote } from "./Note";
import { Panel } from "./OverviewPanel";

const signature = (rows: ModelStatus[]) => rows.map((r) => `${r.model_id}:${r.enabled}`).join("|");

export default function ModelsPanel() {
  const [rows, setRows] = useState<ModelStatus[] | null>(null);
  const [original, setOriginal] = useState("");
  const [busy, setBusy] = useState(false);
  const { note, ok, fail, clear } = useNote();

  const load = useCallback(async () => {
    clear();
    try {
      const o = await ownerApi.overview();
      setRows(o.models);
      setOriginal(signature(o.models));
    } catch (e) {
      fail(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!rows) return <Panel title="Model"><Note note={note} />{!note && <p className="muted">Memuat…</p>}</Panel>;

  // Menukar dua baris bersebelahan.
  const move = (index: number, delta: -1 | 1) => {
    const target = index + delta;
    if (target < 0 || target >= rows.length) return;
    const next = [...rows];
    [next[index], next[target]] = [next[target], next[index]];
    setRows(next);
  };
  const toggle = (index: number) =>
    setRows(rows.map((r, i) => (i === index ? { ...r, enabled: !r.enabled } : r)));

  const dirty = signature(rows) !== original;
  const noneEnabled = !rows.some((r) => r.enabled);

  const save = async () => {
    setBusy(true);
    clear();
    try {
      const result = await ownerApi.saveModelOrder(rows.map((r) => ({ id: r.model_id, enabled: r.enabled })));
      setRows(result);
      setOriginal(signature(result));
      ok("Tersimpan. Urutan baru langsung dipakai.");
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Model" action={<button className="btn-secondary" onClick={() => void load()}>Muat ulang status</button>}>
      <p className="lead">
        Model teratas dicoba lebih dulu. Model dengan cooldown dilewati sementara. Hanya model yang kunci API-nya
        sudah diisi di <code>.env</code> yang muncul di sini; menambah model baru dilakukan di <code>specs.py</code>.
      </p>

      {rows.length === 0 ? (
        <p className="muted">Tidak ada model yang termuat. Periksa kunci API di .env dan log backend.</p>
      ) : (
        <ol className="model-list">
          {rows.map((r, i) => (
            <li key={r.model_id} data-enabled={r.enabled}>
              <span className="model-pos" aria-label={`Prioritas ${i + 1}`}>
                {i + 1}
              </span>
              <div className="model-info">
                <strong>{r.model_id}</strong>
                <span className="small muted">
                  {r.provider ?? "?"} · {r.model ?? "?"}
                </span>
              </div>
              {r.cooldown_remaining_s > 0 && (
                <span className="badge" data-kind="warn">
                  cooldown {Math.ceil(r.cooldown_remaining_s)} dtk
                </span>
              )}
              <label className="check">
                <input type="checkbox" checked={r.enabled} onChange={() => toggle(i)} />
                Aktif
              </label>
              <div className="move">
                <button className="icon-btn" onClick={() => move(i, -1)} disabled={i === 0} aria-label={`Naikkan ${r.model_id}`}>
                  ↑
                </button>
                <button
                  className="icon-btn"
                  onClick={() => move(i, 1)}
                  disabled={i === rows.length - 1}
                  aria-label={`Turunkan ${r.model_id}`}
                >
                  ↓
                </button>
              </div>
            </li>
          ))}
        </ol>
      )}

      {noneEnabled && rows.length > 0 && (
        <p className="note" data-kind="error" role="status">
          Minimal satu model harus aktif.
        </p>
      )}
      <div className="actions">
        <button className="btn-primary" onClick={() => void save()} disabled={busy || !dirty || noneEnabled}>
          Simpan urutan
        </button>
      </div>
      <Note note={note} />
    </Panel>
  );
}
