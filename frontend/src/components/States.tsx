import type { ReactNode } from "react";

import { ApiError, baseUrl } from "../api/client";

export function Loading({ what }: { what: string }) {
  return (
    <p className="state" role="status">
      {what}
    </p>
  );
}

/**
 * Errore: cosa non ha funzionato, contro quale indirizzo, e cosa guardare.
 *
 * Il caso tipico non e' un difetto del frontend: e' il server spento o il
 * tunnel scaduto. Dirlo qui risparmia mezz'ora cercata nel posto sbagliato.
 */
export function ErrorState({ error, what }: { error: Error; what: string }) {
  const hint = error instanceof ApiError ? error.hint : null;
  return (
    <div className="state state--error" role="alert">
      <strong>{what}</strong>
      {error.message} — <code>{baseUrl()}</code>
      {hint && (
        <>
          <br />
          {hint}
        </>
      )}
      {/* error-recovery: un errore senza una via d'uscita lascia solo il tasto
          indietro. Il caso tipico e' il server riavviato o il tunnel che
          torna su: ricaricare e' esattamente la cosa giusta da fare. */}
      <button type="button" className="state__retry" onClick={() => window.location.reload()}>
        Riprova
      </button>
    </div>
  );
}

/** Vuoto legittimo: non c'e' niente da mostrare, e non e' un guasto. */
export function EmptyState({ children }: { children: ReactNode }) {
  return <p className="state">{children}</p>;
}

export function Skeleton({ width = "5rem" }: { width?: string }) {
  return <span className="skeleton" style={{ width }} aria-hidden="true" />;
}

/**
 * Il confine fra quello che e' pubblico e quello che non lo e'.
 *
 * Non e' un muro davanti alla pagina: la pagina c'e' tutta, con le partite
 * giocate, le probabilita' scritte prima del fischio e il risultato accanto.
 * Manca solo la giornata che deve ancora giocarsi, e questa scheda sta dove
 * quella mancanza si vede, senza promettere niente che i numeri non dicano.
 */
export function SoloAbbonati() {
  // Dal 2 dicembre 2026 il modello classico e' gratuito anche sulle partite da
  // giocare; quello che si sblocca con l'accesso e' il modello AI.
  return (
    <div className="gate">
      <p className="gate__title">Il modello AI sulle partite da giocare è riservato agli abbonati.</p>
      <a className="gate__cta" href="#/sign-in">
        Accedi
      </a>
    </div>
  );
}
