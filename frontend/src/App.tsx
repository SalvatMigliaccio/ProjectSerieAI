import { useEffect, useRef } from "react";
import { HashRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";

import { AuthProvider } from "./auth/AuthContext";
import { FavoriteProvider } from "./auth/Favorite";
import { RequireAuth } from "./auth/RequireAuth";
import {
  ForgotPassword,
  ResetPassword,
  MfaCode,
  SignIn,
  SignUp,
  VerifyEmail,
} from "./pages/Account";
import { Amministrazione } from "./pages/dashboard/Amministrazione";
import { Giornata } from "./pages/dashboard/Giornata";
import { Modello } from "./pages/dashboard/Modello";
import { Partita } from "./pages/dashboard/Partita";
import { Pronostici } from "./pages/dashboard/Pronostici";
import { DashboardShell } from "./pages/dashboard/Shell";
import { Squadra } from "./pages/dashboard/Squadra";
import { Stagione } from "./pages/dashboard/Stagione";
import { Hero } from "./pages/Hero";
import { CookiePolicy, Privacy } from "./pages/Legal";
import { Profile } from "./pages/Profile";

const TITOLI: Record<string, string> = {
  "/": "MatchPoint — previsioni Serie A",
  "/dashboard": "Dashboard · MatchPoint",
  "/sign-in": "Accedi · MatchPoint",
  "/sign-in/codice": "Codice di verifica · MatchPoint",
  "/privacy": "Informativa privacy · MatchPoint",
  "/cookie": "Cookie policy · MatchPoint",
  "/sign-up": "Crea un account · MatchPoint",
  "/forgot-password": "Password dimenticata · MatchPoint",
  "/reset-password": "Nuova password · MatchPoint",
  "/verify-email": "Attivazione · MatchPoint",
  "/dashboard/pronostici": "I miei pronostici · MatchPoint",
  "/dashboard/squadra": "La mia squadra · MatchPoint",
  "/dashboard/stagione": "Stagione · MatchPoint",
  "/dashboard/modello": "Modello · MatchPoint",
  "/account": "Il tuo account · MatchPoint",
  "/account/sicurezza": "Sicurezza · Account · MatchPoint",
  "/account/sessioni": "Sessioni · Account · MatchPoint",
  "/dashboard/admin": "Amministrazione · MatchPoint",
  "/dashboard/admin/utenti": "Utenti · Amministrazione · MatchPoint",
  "/dashboard/admin/registro": "Registro · Amministrazione · MatchPoint",
  "/dashboard/admin/metriche": "Metriche · Amministrazione · MatchPoint",
  "/dashboard/admin/pipeline": "Pipeline · Amministrazione · MatchPoint",
};

/**
 * Cosa succede quando cambia pagina.
 *
 * FUOCO. In un'applicazione a pagina singola il browser non sa che la pagina
 * e' cambiata: il fuoco resta sul link appena premuto, che nella pagina nuova
 * non esiste piu', e chi usa uno screen reader non sente niente. Qui il fuoco
 * va al contenuto principale (`#contenuto`) e il titolo della scheda cambia,
 * che e' la prima cosa che uno screen reader annuncia.
 *
 * IN CIMA. Arrivando dalla landing scorsa a meta', la dashboard si apriva
 * alla stessa altezza — in mezzo alla classifica invece che sulla giornata.
 *
 * Solo sul cambio di percorso, non sui parametri: cambiare giornata nella
 * dashboard (`?g=5`) non e' una pagina nuova, e riportare in cima a ogni clic
 * sarebbe il contrario di cio' che serve. Al primo caricamento non tocca
 * niente: il browser sta gia' facendo la cosa giusta.
 */
function CambioPagina() {
  const { pathname } = useLocation();
  // Si confronta il percorso, non si contano le esecuzioni. La prima versione
  // teneva un segnaposto "primo caricamento": ma in sviluppo `StrictMode`
  // esegue ogni effetto due volte, la seconda trovava il segnaposto gia'
  // consumato e portava il fuoco sul contenuto appena aperta la pagina — il
  // primo Tab saltava marchio, menu e proprio il link "salta al contenuto".
  const ultimo = useRef(pathname);

  useEffect(() => {
    document.title = TITOLI[pathname] ?? TITOLI["/"] ?? "MatchPoint";
    if (ultimo.current === pathname) return;
    ultimo.current = pathname;
    window.scrollTo({ top: 0 });
    document.getElementById("contenuto")?.focus({ preventScroll: true });
  }, [pathname]);

  return null;
}

/**
 * Due schermate.
 *
 * HashRouter e non BrowserRouter: il sito e' statico e puo' finire su un
 * qualsiasi host senza regole di rewrite. Con i path veri, ricaricare
 * `/dashboard` darebbe 404 su chiunque non sia configurato apposta; con
 * l'hash funziona ovunque, anche aprendo il `dist/` da un server banale.
 */
export function App() {
  return (
    <HashRouter>
      <AuthProvider>
        <FavoriteProvider>
        <CambioPagina />
        <Routes>
          {/* The landing page stays open: it sells the thing. */}
          <Route path="/" element={<Hero />} />

          <Route path="/account/:sezione?" element={<Profile />} />
          {/* L'amministrazione sta nella dashboard; il vecchio indirizzo ci porta. */}
          <Route path="/admin/*" element={<Navigate to="/dashboard/admin" replace />} />
          <Route path="/sign-in" element={<SignIn />} />
          <Route path="/sign-in/codice" element={<MfaCode />} />
          <Route path="/sign-up" element={<SignUp />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/reset-password" element={<ResetPassword />} />
          <Route path="/verify-email" element={<VerifyEmail />} />
          {/* Pubbliche per legge: l'informativa si legge PRIMA di registrarsi. */}
          <Route path="/privacy" element={<Privacy />} />
          <Route path="/cookie" element={<CookiePolicy />} />

          {/* DIETRO L'ACCESSO, dal 9 ottobre 2026. Dalla fase 4 era aperta,
              con lo storico pubblico come vetrina; ora la dashboard si vede
              solo da autenticati. E' una scelta di interfaccia, non di
              protezione: le rotte pubbliche dell'API (`routes.public`)
              continuano a servire lo storico a chiunque le chiami. */}
          <Route
            path="/dashboard"
            element={
              <RequireAuth>
                <DashboardShell />
              </RequireAuth>
            }
          >
            <Route index element={<Giornata />} />
            <Route path="pronostici" element={<Pronostici />} />
            <Route path="partita/:giornata/:casa/:fuori" element={<Partita />} />
            <Route path="squadra" element={<Squadra />} />
            <Route path="stagione" element={<Stagione />} />
            <Route path="modello" element={<Modello />} />
            {/* Solo per chi ha `users:manage`: la schermata lo controlla da
                se', e il server rifiuta comunque ogni chiamata. */}
            <Route path="admin/:sezione?/:id?" element={<Amministrazione />} />
          </Route>
          {/* Il primo indirizzo dei pronostici, prima che entrassero nella
              dashboard: un link salvato continua a portare nel posto giusto. */}
          <Route path="/pronostici" element={<Navigate to="/dashboard/pronostici" replace />} />
          <Route path="*" element={<Hero />} />
        </Routes>
        </FavoriteProvider>
      </AuthProvider>
    </HashRouter>
  );
}
