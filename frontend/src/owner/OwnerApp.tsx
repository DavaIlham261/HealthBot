// Halaman pemilik (/owner). Cloudflare Access sudah memastikan hanya emailmu yang sampai di
// sini; backend memeriksa ulang di setiap permintaan. Ada lima tab: Chat (tanpa kuota),
// Ringkasan, Batas demo, Model, dan Prompt.

import { useEffect, useState } from "react";
import { ApiError, ownerChatApi } from "../api";
import ChatScreen from "../components/ChatScreen";
import { ownerApi } from "../ownerApi";
import { useChat } from "../useChat";
import LimitsPanel from "./LimitsPanel";
import ModelsPanel from "./ModelsPanel";
import OverviewPanel from "./OverviewPanel";
import PromptsPanel from "./PromptsPanel";

type Tab = "chat" | "ringkasan" | "batas" | "model" | "prompt";

const TABS: { id: Tab; label: string }[] = [
  { id: "chat", label: "Chat" },
  { id: "ringkasan", label: "Ringkasan" },
  { id: "batas", label: "Batas demo" },
  { id: "model", label: "Model" },
  { id: "prompt", label: "Prompt" },
];

/** Penjelasan yang berguna bila halaman pemilik tidak bisa dibuka. */
function accessProblem(e: ApiError): string {
  switch (e.status) {
    case 401:
      return "Kamu belum masuk lewat Cloudflare Access, atau sesi login sudah habis. Muat ulang halaman ini. Bila tetap begini, periksa bahwa path /owner dan /api/owner sudah dilindungi di dashboard Cloudflare.";
    case 403:
      return "Akun ini tidak ada di daftar pemilik (OWNER_EMAILS di backend).";
    case 404:
      return "Mode pemilik belum diaktifkan di server. Isi OWNER_EMAILS, CF_ACCESS_TEAM_DOMAIN, dan CF_ACCESS_AUD di .env, lalu restart backend.";
    default:
      return e.message;
  }
}

export default function OwnerApp() {
  // Chat pemilik hidup di sini (bukan di tab) supaya percakapan tidak hilang saat pindah tab.
  const chat = useChat(ownerChatApi);
  const [tab, setTab] = useState<Tab>("chat");
  const [email, setEmail] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  useEffect(() => {
    ownerApi
      .me()
      .then((r) => setEmail(r.email))
      .catch((e) => setProblem(e instanceof ApiError ? accessProblem(e) : "Terjadi kesalahan yang tidak terduga."));
  }, []);

  if (problem) {
    return (
      <main className="gate">
        <h1>Halaman pemilik tidak dapat dibuka</h1>
        <p>{problem}</p>
        <p>
          <a href="/">Kembali ke beranda</a>
        </p>
      </main>
    );
  }
  if (!email) {
    return (
      <main className="gate">
        <p className="muted">Memeriksa login…</p>
      </main>
    );
  }

  return (
    <div className="owner-shell">
      <header className="owner-nav">
        <nav role="tablist" aria-label="Bagian halaman pemilik">
          {TABS.map((t) => (
            <button
              key={t.id}
              role="tab"
              aria-selected={tab === t.id}
              className="tab"
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </nav>
        <span className="owner-who small muted">{email}</span>
      </header>
      <div className="owner-body" role="tabpanel">
        {tab === "chat" && <ChatScreen chat={chat} title="HealthBot · pemilik" />}
        {tab === "ringkasan" && <OverviewPanel />}
        {tab === "batas" && <LimitsPanel />}
        {tab === "model" && <ModelsPanel />}
        {tab === "prompt" && <PromptsPanel />}
      </div>
    </div>
  );
}
