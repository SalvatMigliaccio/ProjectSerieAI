/**
 * L'interruttore fra modello classico (M1) e modello AI (M5).
 *
 * UN SOLO CONTROLLO, NON DUE PULSANTI. Due pastiglie separate, accanto ai
 * filtri di mercato che hanno lo stesso aspetto, non dicevano quale fosse
 * attiva ne' che si escludessero a vicenda. Qui le due voci stanno nella
 * stessa guida e un cursore scorre sotto quella scelta: si vede che e' una
 * scelta fra due, e quale.
 *
 * SEMANTICA DA GRUPPO DI OPZIONI (radiogroup): una sola selezionata, Tab entra
 * sulla voce attiva, le frecce spostano la scelta. Il cursore e' solo
 * decorazione (`aria-hidden`): lo stato lo dice `aria-checked`, e il testo
 * attivo cambia anche peso, non solo colore.
 */

import { useRef, type KeyboardEvent } from "react";

export type Modello = "classico" | "ai";

const VOCI: Array<[Modello, string]> = [
  ["classico", "Modello classico"],
  ["ai", "Modello AI"],
];

export function ModelSwitch({ value, onChange }: {
  value: Modello;
  onChange: (m: Modello) => void;
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  const tasti = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const indice = event.key === "Home" ? 0
      : event.key === "End" ? VOCI.length - 1
      : (VOCI.findIndex(([v]) => v === value) + 1) % VOCI.length;
    const scelta = VOCI[indice];
    if (!scelta) return;
    onChange(scelta[0]);
    refs.current[indice]?.focus();
  };

  return (
    <div className="model-switch" role="radiogroup" aria-label="Modello" data-value={value}
         onKeyDown={tasti}>
      <span className="model-switch__thumb" aria-hidden="true" />
      {VOCI.map(([voce, etichetta], i) => (
        <button
          key={voce}
          ref={(el) => { refs.current[i] = el; }}
          type="button"
          role="radio"
          aria-checked={value === voce}
          tabIndex={value === voce ? 0 : -1}
          className="model-switch__opt"
          onClick={() => onChange(voce)}
        >
          {etichetta}
        </button>
      ))}
    </div>
  );
}
