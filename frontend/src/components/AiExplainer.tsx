/**
 * Come funziona il modello AI, in parole: cosa fa, cosa usa, cosa dicono i test.
 *
 * SOLO COSE MISURATE. Ogni frase qui sotto viene da CLAUDE.md, dove ci sono i
 * numeri e il metodo: cosa e' M5, su quali partite e' stato provato, e il
 * risultato — indistinguibile dal mercato. Una sezione che spiega un modello
 * "AI" e' esattamente il posto dove e' facile promettere di piu' di quello che
 * il modello fa; per questo non dice niente che non sia stato verificato.
 */

export function AiExplainer() {
  return (
    <section className="aiex" aria-labelledby="aiex-titolo">
      <h2 id="aiex-titolo" className="aitr__title">Come funziona il modello AI</h2>
      <div className="aiex__grid">
        <div className="aiex__item">
          <h3>Non guarda le quote</h3>
          <p>
            È un modello LightGBM che prevede i gol di ciascuna squadra partendo{" "}
            <strong>solo dai dati di gioco</strong>. Le quote dei bookmaker non entrano in
            nessun modo: è un'opinione indipendente dal mercato, ed è per questo che a volte se
            ne discosta parecchio.
          </p>
        </div>
        <div className="aiex__item">
          <h3>Cosa guarda</h3>
          <p>
            La forma recente delle due squadre: gol attesi (xG), tiri, pressing (PPDA), azioni
            pericolose, punti attesi. Le medie scorrono senza azzerarsi a fine stagione. Viene
            riaddestrato da zero a ogni giornata.
          </p>
        </div>
        <div className="aiex__item">
          <h3>Cosa dicono i test</h3>
          <p>
            Su 1140 partite di tre stagioni, mai viste durante l'addestramento, sbaglia{" "}
            <strong>più delle quote</strong>: RPS 0,1944 contro 0,1881, una differenza che
            l'intervallo di confidenza non lascia attribuire al caso. Ricostruisce circa
            l'85% di quello che le quote sanno, partendo solo dal campo.
          </p>
        </div>
        <div className="aiex__item">
          <h3>Perché è una seconda opinione</h3>
          <p>
            Classico e AI hanno ciascuno il proprio track record, scritto prima del fischio e
            misurato allo stesso modo. Le selezioni dichiarate restano quelle del classico: l'AI
            diventerebbe il modello principale solo se battesse il mercato con un margine
            statisticamente netto.
          </p>
        </div>
      </div>
    </section>
  );
}
