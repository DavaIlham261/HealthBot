// Ringkasan: pemakaian hari ini, statistik 24 jam terakhir, dan jejak panggilan LLM terbaru.

import { useCallback, useEffect, useState } from "react";
import { ownerApi } from "../ownerApi";
import type { Overview, Trace } from "../types";
import { formatDateTime, formatMs, formatNumber } from "../utils";
import { Note, useNote } from "./Note";

export default function OverviewPanel() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [traces, setTraces] = useState<Trace[]>([]);
  const { note, fail, clear } = useNote();

  const load = useCallback(async () => {
    clear();
    try {
      const [o, t] = await Promise.all([ownerApi.overview(), ownerApi.traces(30)]);
      setOverview(o);
      setTraces(t);
    } catch (e) {
      fail(e);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (!overview) return <Panel title="Ringkasan"><Note note={note} />{!note && <p className="muted">Memuat…</p>}</Panel>;

  const t = overview.traces;
  const limit = overview.limits.global_daily_limit;

  return (
    <Panel title="Ringkasan" action={<button className="btn-secondary" onClick={() => void load()}>Muat ulang</button>}>
      <Note note={note} />
      {!overview.service_ready && (
        <p className="note" data-kind="error" role="alert">
          Layanan chat belum siap (model embedding belum termuat). Cek log backend.
        </p>
      )}

      <section>
        <h3>Hari ini</h3>
        <dl className="stats">
          <Stat label="Pesan pengunjung" value={`${formatNumber(overview.usage_today.messages)} dari ${formatNumber(limit)}`} />
          <Stat label="Pengunjung aktif" value={formatNumber(overview.usage_today.active_visitors)} />
        </dl>
      </section>

      <section>
        <h3>{t.hours} jam terakhir</h3>
        <dl className="stats">
          <Stat label="Jawaban sukses" value={formatNumber(t.answered)} />
          <Stat label="Gagal" value={formatNumber(t.errors)} warn={t.errors > 0} />
          <Stat label="Pindah ke model cadangan" value={formatNumber(t.fallbacks)} />
          <Stat label="Waktu rata-rata" value={formatMs(t.avg_latency_ms)} />
          <Stat label="Token masuk" value={formatNumber(t.prompt_tokens)} />
          <Stat label="Token keluar" value={formatNumber(t.completion_tokens)} />
        </dl>
        {t.by_model.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th className="num">Jawaban</th>
                  <th className="num">Token masuk</th>
                  <th className="num">Token keluar</th>
                  <th className="num">Rata-rata</th>
                </tr>
              </thead>
              <tbody>
                {t.by_model.map((m) => (
                  <tr key={m.model_id}>
                    <td>{m.model_id}</td>
                    <td className="num">{formatNumber(m.count)}</td>
                    <td className="num">{formatNumber(m.prompt_tokens)}</td>
                    <td className="num">{formatNumber(m.completion_tokens)}</td>
                    <td className="num">{formatMs(m.avg_latency_ms)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section>
        <h3>Panggilan terbaru</h3>
        <p className="muted small">Hanya metadata teknis; isi pertanyaan dan jawaban tidak disimpan di sini.</p>
        {traces.length === 0 ? (
          <p className="muted">Belum ada panggilan.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Waktu</th>
                  <th>Model</th>
                  <th className="num">Token</th>
                  <th className="num">Waktu</th>
                  <th>Hasil</th>
                </tr>
              </thead>
              <tbody>
                {traces.map((r) => (
                  <tr key={r.id}>
                    <td>{formatDateTime(r.created_at)}</td>
                    <td>{r.model_id ?? "-"}</td>
                    <td className="num">
                      {r.prompt_tokens !== null ? `${formatNumber(r.prompt_tokens)} / ${formatNumber(r.completion_tokens)}` : "-"}
                    </td>
                    <td className="num">{formatMs(Object.values(r.timings_ms).reduce((a, b) => a + b, 0) || null)}</td>
                    <td>
                      {r.error ? (
                        <span className="badge" data-kind="warn">{r.error}</span>
                      ) : r.fallback_depth > 0 ? (
                        <span className="badge">cadangan ke-{r.fallback_depth}</span>
                      ) : (
                        "ok"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </Panel>
  );
}

function Stat({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div className="stat" data-warn={warn}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

/** Kerangka halaman panel: judul, tombol aksi di kanan, lalu isi. */
export function Panel({
  title,
  action,
  children,
}: {
  title: string;
  action?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="panel-scroll">
      <div className="panel">
        <header className="panel-head">
          <h2>{title}</h2>
          {action}
        </header>
        {children}
      </div>
    </div>
  );
}
