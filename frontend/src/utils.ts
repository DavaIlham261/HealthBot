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
