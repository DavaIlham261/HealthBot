/** Hanya tautan http(s) yang boleh dijadikan <a>. Menolak "javascript:" dan sejenisnya. */
export function isHttpUrl(value: string): boolean {
  try {
    const u = new URL(value);
    return u.protocol === "https:" || u.protocol === "http:";
  } catch {
    return false;
  }
}

/**
 * Judul singkat dari alamat artikel.
 * "https://www.alodokter.com/4-faktor-penyebab-dbd" -> "4 faktor penyebab dbd"
 */
export function sourceLabel(url: string): string {
  try {
    const u = new URL(url);
    const last = u.pathname.split("/").filter(Boolean).pop();
    if (!last) return u.hostname.replace(/^www\./, "");
    return decodeURIComponent(last).replace(/[-_]+/g, " ").trim();
  } catch {
    return url;
  }
}

export function sourceHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** Jam reset kuota, ditampilkan dalam WIB. */
export function formatResetTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return (
    d.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jakarta" }) +
    " WIB"
  );
}

/** Tanggal dan jam singkat dalam WIB, mis. "24 Des 2026, 08.10". */
export function formatDateTime(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleString("id-ID", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "Asia/Jakarta",
  });
}

/** Angka dengan pemisah ribuan gaya Indonesia, mis. 12.345. */
export function formatNumber(n: number | null | undefined): string {
  return n === null || n === undefined ? "-" : n.toLocaleString("id-ID");
}

/** Milidetik jadi teks ringkas: 850 -> "850 md", 5200 -> "5,2 dtk". */
export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "-";
  return ms < 1000 ? `${ms} md` : `${(ms / 1000).toLocaleString("id-ID", { maximumFractionDigits: 1 })} dtk`;
}
