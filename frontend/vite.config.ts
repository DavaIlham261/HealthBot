import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Konfigurasi Vite (alat yang menjalankan dan membangun frontend).
//
// Saat `npm run dev`, browser membuka http://localhost:5173. Semua permintaan
// ke /api dan /health diteruskan ke backend di port 8000. Dengan begitu kode
// frontend cukup memanggil "/api/..." (alamat relatif), sama seperti di produksi
// ketika nginx yang meneruskannya. Cookie pengunjung juga tetap satu asal (origin),
// jadi tidak perlu mengatur CORS.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/health": "http://localhost:8000",
    },
  },
});
