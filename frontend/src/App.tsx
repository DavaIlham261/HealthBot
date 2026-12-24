// Komponen utama. Isinya hanya menyusun dua bagian layar: daftar percakapan di kiri
// (Sidebar) dan percakapan yang sedang dibuka di kanan (ChatView).
// Semua data dan aksi datang dari useChat().

import { useState } from "react";
import ChatView from "./components/ChatView";
import Sidebar from "./components/Sidebar";
import { useChat } from "./useChat";

export default function App() {
  const chat = useChat();
  // Hanya dipakai di layar kecil: laci daftar percakapan terbuka atau tertutup.
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="app">
      <Sidebar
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
        onClearAll={() => void chat.clearAllData()}
      />
      <ChatView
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
