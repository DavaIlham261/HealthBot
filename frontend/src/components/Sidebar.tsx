// Panel kiri: nama aplikasi, tombol percakapan baru, daftar percakapan, dan sisa kuota.

import type { Limits, Session } from "../types";
import { formatResetTime } from "../utils";

interface Props {
  title: string;
  open: boolean; // hanya berpengaruh di layar kecil
  sessions: Session[];
  activeId: string | null;
  limits: Limits | null;
  busy: boolean;
  onClose: () => void;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onDelete: (id: string) => void;
  /** Tidak diisi di halaman pemilik: tombol "hapus semua data" tidak ditampilkan. */
  onClearAll?: () => void;
}

/** Logo kecil: kotak teal dengan tanda tambah. */
function Mark() {
  return (
    <svg className="mark" viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="currentColor" />
      <path d="M13 7h6v6h6v6h-6v6h-6v-6H7v-6h6z" fill="var(--accent-ink)" />
    </svg>
  );
}

export default function Sidebar(props: Props) {
  const { sessions, activeId, limits, busy } = props;

  const confirmDelete = (s: Session) => {
    if (window.confirm(`Hapus percakapan "${s.title ?? "Percakapan baru"}"?`)) props.onDelete(s.id);
  };
  const confirmClearAll = () => {
    if (
      window.confirm("Hapus semua percakapan dan data kunjunganmu dari server? Tindakan ini tidak bisa dibatalkan.")
    ) {
      props.onClearAll?.();
    }
  };

  const share = limits && limits.daily_limit > 0 ? limits.remaining / limits.daily_limit : 1;

  return (
    <>
      {/* Latar gelap di belakang laci pada layar kecil; klik untuk menutup. */}
      <div className="scrim" data-open={props.open} onClick={props.onClose} />
      <aside className="sidebar" data-open={props.open} aria-label="Percakapan">
        <div className="brand">
          <Mark />
          <span>{props.title}</span>
        </div>

        <button className="btn-primary" onClick={props.onNewChat} disabled={busy}>
          Percakapan baru
        </button>

        <nav className="sessions">
          {sessions.length === 0 ? (
            <p className="muted small">Percakapanmu akan muncul di sini.</p>
          ) : (
            <ul>
              {sessions.map((s) => (
                <li key={s.id} className="session-row" data-active={s.id === activeId}>
                  <button
                    className="session"
                    onClick={() => props.onSelect(s.id)}
                    disabled={busy}
                    aria-current={s.id === activeId ? "page" : undefined}
                  >
                    {s.title ?? "Percakapan baru"}
                  </button>
                  <button
                    className="icon-btn"
                    onClick={() => confirmDelete(s)}
                    disabled={busy}
                    aria-label={`Hapus percakapan ${s.title ?? "baru"}`}
                    title="Hapus"
                  >
                    ×
                  </button>
                </li>
              ))}
            </ul>
          )}
        </nav>

        <div className="sidebar-foot">
          {limits && (
            <div className="quota">
              <div
                className="quota-bar"
                role="progressbar"
                aria-label="Sisa pertanyaan hari ini"
                aria-valuemin={0}
                aria-valuemax={limits.daily_limit}
                aria-valuenow={limits.remaining}
              >
                <span style={{ width: `${Math.round(share * 100)}%` }} data-low={limits.remaining <= 3} />
              </div>
              <p className="small">
                {limits.remaining} dari {limits.daily_limit} pertanyaan tersisa hari ini
              </p>
              <p className="small muted">Kuota diatur ulang pukul {formatResetTime(limits.resets_at)}</p>
            </div>
          )}
          {props.onClearAll && (
            <button className="link-btn" onClick={confirmClearAll} disabled={busy}>
              Hapus semua data saya
            </button>
          )}
        </div>
      </aside>
    </>
  );
}
