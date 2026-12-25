// Batas pemakaian demo untuk pengunjung anonim. Perubahan berlaku seketika (tanpa restart)
// dan tersimpan di database. Pemilik tidak pernah terkena batas ini.

import { useEffect, useState } from "react";
import { ownerApi } from "../ownerApi";
import type { DemoLimits, Overview } from "../types";
import { formatNumber } from "../utils";
import { Note, useNote } from "./Note";
import { Panel } from "./OverviewPanel";

interface Field {
  key: keyof DemoLimits;
  label: string;
  help: string;
  min: number;
  max: number;
}

const FIELDS: Field[] = [
  {
    key: "visitor_daily_limit",
    label: "Pertanyaan per pengunjung per hari",
    help: "Jatah satu pengunjung (satu cookie). Isi 0 untuk menutup demo.",
    min: 0,
    max: 10_000,
  },
  {
    key: "global_daily_limit",
    label: "Pertanyaan seluruh pengunjung per hari",
    help: "Rem utama untuk kuota gratis LLM. Bila habis, semua pengunjung ditolak sampai tengah malam WIB. Isi 0 untuk menutup demo.",
    min: 0,
    max: 100_000,
  },
  {
    key: "messages_per_minute",
    label: "Pesan per menit per pengunjung",
    help: "Menahan spam dan klik ganda.",
    min: 1,
    max: 600,
  },
  {
    key: "new_visitors_per_hour_per_ip",
    label: "Pengunjung baru per jam per alamat IP",
    help: "Mencegah orang menghapus cookie berulang kali demi mendapat jatah baru.",
    min: 1,
    max: 10_000,
  },
  {
    key: "max_sessions_per_visitor",
    label: "Percakapan tersimpan per pengunjung",
    help: "Setelah penuh, pengunjung harus menghapus percakapan lama.",
    min: 1,
    max: 1_000,
  },
];

type Form = Record<keyof DemoLimits, string>;

const toForm = (l: DemoLimits): Form =>
  Object.fromEntries(FIELDS.map((f) => [f.key, String(l[f.key])])) as Form;

export default function LimitsPanel() {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [saved, setSaved] = useState<DemoLimits | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const { note, ok, fail, clear } = useNote();

  useEffect(() => {
    ownerApi
      .overview()
      .then((o) => {
        setOverview(o);
        setSaved(o.limits);
        setForm(toForm(o.limits));
      })
      .catch(fail);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (!form || !saved || !overview) {
    return <Panel title="Batas demo"><Note note={note} />{!note && <p className="muted">Memuat…</p>}</Panel>;
  }

  // Ubah teks isian menjadi angka; null bila bukan bilangan bulat dalam rentang yang diizinkan.
  const parsed: Partial<DemoLimits> = {};
  const invalid = new Set<keyof DemoLimits>();
  for (const f of FIELDS) {
    const raw = form[f.key].trim();
    const n = Number(raw);
    if (raw === "" || !Number.isInteger(n) || n < f.min || n > f.max) invalid.add(f.key);
    else parsed[f.key] = n;
  }
  const dirty = FIELDS.some((f) => String(saved[f.key]) !== form[f.key].trim());
  const closed = parsed.visitor_daily_limit === 0 || parsed.global_daily_limit === 0;

  const save = async () => {
    if (invalid.size > 0) return;
    setBusy(true);
    clear();
    try {
      const result = await ownerApi.saveLimits(parsed as DemoLimits);
      setSaved(result);
      setForm(toForm(result));
      ok("Tersimpan. Batas baru langsung berlaku.");
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    if (!window.confirm("Kembalikan semua batas ke nilai dari file .env?")) return;
    setBusy(true);
    clear();
    try {
      const result = await ownerApi.resetLimits();
      setSaved(result);
      setForm(toForm(result));
      ok("Dikembalikan ke nilai .env.");
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Batas demo">
      <p className="lead">
        Hari ini terpakai {formatNumber(overview.usage_today.messages)} dari{" "}
        {formatNumber(overview.limits.global_daily_limit)} pesan pengunjung. Batas ini hanya berlaku untuk
        pengunjung anonim, bukan untuk kamu.
      </p>

      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        {FIELDS.map((f) => (
          <div className="field" key={f.key}>
            <label htmlFor={f.key}>{f.label}</label>
            <input
              id={f.key}
              type="number"
              inputMode="numeric"
              min={f.min}
              max={f.max}
              value={form[f.key]}
              aria-invalid={invalid.has(f.key)}
              aria-describedby={`${f.key}-help`}
              onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            />
            <p id={`${f.key}-help`} className="small muted">
              {f.help} Nilai di .env: {formatNumber(overview.limits_defaults[f.key])}. Rentang {formatNumber(f.min)}–
              {formatNumber(f.max)}.
            </p>
          </div>
        ))}

        {closed && (
          <p className="note" data-kind="error" role="status">
            Dengan nilai 0, pengunjung tidak bisa bertanya sama sekali. Kamu sendiri tetap bisa memakai tab Chat.
          </p>
        )}

        <div className="actions">
          <button type="submit" className="btn-primary" disabled={busy || !dirty || invalid.size > 0}>
            Simpan
          </button>
          <button type="button" className="btn-secondary" onClick={() => void reset()} disabled={busy}>
            Kembalikan ke nilai .env
          </button>
        </div>
        <Note note={note} />
      </form>
    </Panel>
  );
}
