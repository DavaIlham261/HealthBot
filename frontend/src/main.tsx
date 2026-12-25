// Titik masuk aplikasi: memasang komponen utama ke elemen <div id="root"> di index.html.
// Alamat /owner menampilkan halaman pemilik; alamat lain menampilkan chat publik.
// (Cukup membaca alamat sekali; tidak perlu library router untuk dua halaman.)

import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/source-serif-4";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import OwnerApp from "./owner/OwnerApp";
import "./styles.css";

const path = window.location.pathname.replace(/\/+$/, "");
const isOwnerPage = path === "/owner" || path.startsWith("/owner/");

createRoot(document.getElementById("root")!).render(<StrictMode>{isOwnerPage ? <OwnerApp /> : <App />}</StrictMode>);
