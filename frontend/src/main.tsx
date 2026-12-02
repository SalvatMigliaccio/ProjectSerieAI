import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

// IBM Plex Sans per tutto, numeri compresi (cifre tabulari, `.num`). Un
// carattere solo: dal 2 dicembre 2026 anche senza il gemello monospaziato,
// che dava alle tabelle un'aria da terminale. Poppins nei titoli era la firma di ogni
// pagina "startup", e il corsivo Caveat non c'entrava con un prodotto di dati.
// Impacchettati con l'app e non presi da un CDN: la dashboard deve funzionare
// anche senza rete, e un font che cade in silenzio sul fallback di sistema
// cambia l'aspetto di tutta la pagina.
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";

import { App } from "./App";
import "./styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("manca #root in index.html");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
