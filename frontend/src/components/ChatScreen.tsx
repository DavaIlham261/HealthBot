// Layar chat lengkap (daftar percakapan di kiri, percakapan di kanan).
// Dipakai dua kali: halaman publik (App) dan tab "Chat" di halaman pemilik. Datanya datang
// dari useChat(), jadi perbedaan keduanya hanya pada jalur API yang dipakai.

import { useState } from "react";
import type { Chat } from "../useChat";
import ChatView from "./ChatView";
import Sidebar from "./Sidebar";

export default function ChatScreen({ chat, title = "HealthBot" }: { chat: Chat; title?: string }) {
  // Hanya dipakai di layar kecil: laci daftar percakapan terbuka atau tertutup.
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="app">
      <Sidebar
        title={title}
        open={menuOpen}
        sessions={chat.sessions}
        activeId={chat.activeId}
        limits={chat.limits}
        busy={chat.busy}
        onClose={() => setMenuOpen(false)}
        onNewChat={() => {
          chat.newChat();
          setMenuOpen(false);
        }}
        onSelect={(id) => {
          void chat.selectSession(id);
          setMenuOpen(false);
        }}
        onDelete={(id) => void chat.removeSession(id)}
        onClearAll={chat.canClearAll ? () => void chat.clearAllData() : undefined}
      />
      <ChatView
        title={title}
        sessionKey={chat.activeId}
        messages={chat.messages}
        busy={chat.busy}
        error={chat.error}
        limits={chat.limits}
        onSend={chat.send}
        onDismissError={chat.dismissError}
        onOpenMenu={() => setMenuOpen(true)}
      />
    </div>
  );
}
