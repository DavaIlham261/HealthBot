// Halaman publik: chat anonim dengan kuota harian.
// Semua data dan aksi datang dari useChat(); tampilannya ada di ChatScreen.

import ChatScreen from "./components/ChatScreen";
import { visitorApi } from "./api";
import { useChat } from "./useChat";

export default function App() {
  const chat = useChat(visitorApi);
  return <ChatScreen chat={chat} />;
}
