// Titik masuk aplikasi: memasang komponen <App /> ke elemen <div id="root"> di index.html.

import "@fontsource-variable/instrument-sans";
import "@fontsource-variable/source-serif-4";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
