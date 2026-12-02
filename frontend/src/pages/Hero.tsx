import { Link } from "react-router-dom";

import { api } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import type { MLRound, Match, Round, Scorer, StandingRow } from "../api/types";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { HowItWorks } from "../components/HowItWorks";
import { MarketHitsPanel } from "../components/MarketHitsPanel";
import { Colophon, Eyebrow, Masthead } from "../components/Layout";
import { StandingsPanel } from "../components/StandingsPanel";
import { ErrorState, Skeleton } from "../components/States";
import { useApi } from "../hooks/useApi";
import { chiavePartita, conModelloAi } from "../lib/ai";
import { localTime, num, prob, ratio } from "../lib/format";

/**
 * La landing.
 *
 * QUELLO CHE NON PROMETTE, E PERCHE'. Niente "intelligenza artificiale" ne'
 * "previsioni accurate": il modello in produzione e' la quota di apertura del
 * book con il margine tolto, e il GBM e' risultato indistinguibile dal mercato
 * su 1140 partite. Il track record e' pubblicato due schermate piu' in la' e
 * smentirebbe lo slogan da solo.
 *
 * TUTTO QUELLO CHE SI VEDE E' UN DATO VERO. Il tablet mostra la giornata
 * realmente in registro, le schede flottanti la serie dell'RPS e la classifica
 * calcolata dai risultati. Un finto screenshot sarebbe stato piu' facile e non
 * avrebbe dimostrato niente.
 */

/**
 * La giornata in vetrina, che dipende da CHI GUARDA.
 *
 * Chi puo' vedere le partite non ancora giocate (`picks:read`) vede l'ultima
 * giornata con previsioni, cioe' la prossima. Tutti gli altri vedono l'ultima
 * con almeno un risultato: l'API filtra le partite future per chi non ha quel
 * permesso, e scegliere la prossima giornata dava loro una lista VUOTA — il
 * tablet restava sullo scheletro di caricamento per sempre, da ogni venerdi'
 * in cui `predict_round` registrava il turno nuovo. L'ultima giornata giocata
 * invece e' sempre pubblica (`routes.FREE_WINDOW_DAYS` e il suo pavimento).
 */
function showcaseRound(rounds: Round[] | null, seesUpcoming: boolean): Round | null {
  if (!rounds) return null;
  const predicted = rounds.filter((round) => (round.matches_predicted ?? 0) > 0);
  if (seesUpcoming) return predicted.at(-1) ?? null;
  return predicted.filter((round) => round.matches_resolved > 0).at(-1) ?? null;
}

function OddsRow({ match, compact = false }: { match: Match; compact?: boolean }) {
  const cells: Array<["H" | "D" | "A", string, number | null]> = [
    ["H", "1", match.p_home],
    ["D", "X", match.p_draw],
    ["A", "2", match.p_away],
  ];
  return (
    <div className="odds-row">
      {cells.map(([code, label, value]) => (
        <div
          key={code}
          className={`odds-cell${code === match.predicted_outcome ? " odds-cell--best" : ""}`}
          style={compact ? { padding: "0.5rem 0.25rem" } : undefined}
        >
          <span className="odds-cell__key">{label}</span>
          <span className="odds-cell__value">{prob(value)}</span>
        </div>
      ))}
    </div>
  );
}

/**
 * Quante volte, su cento, l'esito 1X2 piu' probabile secondo il modello e'
 * uscito davvero nelle 1140 partite di prova (2023/24-2025/26, walk-forward).
 * Riportato in CLAUDE.md ("esito piu' probabile: 53.9%").
 *
 * PERCHE' SERVE IN PAGINA. "52% indovinate" da solo sembra un lancio di
 * moneta, e lo sembra a chiunque non sappia che nel calcio il pareggio esiste
 * e il favorito perde spesso. Accanto al valore dei test si legge per quello
 * che e': in linea, sopra o sotto quanto ci si aspetta. E' un numero storico e
 * congelato, non una regola viva: per questo sta qui e non in un endpoint.
 */
const INDOVINATE_TEST = 0.539;

const LETTERA: Record<string, string> = { W: "V", D: "N", L: "P" };
const PAROLA: Record<string, string> = { W: "vittoria", D: "pareggio", L: "sconfitta" };

/** "2,5": una cifra decimale, alla italiana. */
function media(valore: number): string {
  return valore.toLocaleString("it-IT", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
}

/**
 * Una barra della classifica: nome e dettaglio sopra, la barra con il numero
 * DENTRO, alla sua estremita'.
 *
 * Il numero dentro la barra e non in una colonna a parte: in 208 pixel una
 * terza colonna rubava spazio alla barra, che diventava un filo. Il primo ha
 * il riempimento pieno, gli altri piu' tenue: chi guida si vede senza leggere.
 */
function Barra({ nome, titolo, dettaglio, valore, quota, primo }: {
  nome: string;
  titolo?: string;
  dettaglio?: string;
  valore: number;
  quota: number;
  primo: boolean;
}) {
  return (
    <div className={`fbar${primo ? " fbar--primo" : ""}`}>
      <div className="fbar__head">
        <span className="fbar__nome" title={titolo}>{nome}</span>
        {dettaglio && <span className="fbar__dettaglio">{dettaglio}</span>}
      </div>
      <div className="fbar__track">
        {/* Un minimo di larghezza: un valore piccolo deve comunque contenere
            il suo numero, o la barra diventa una cifra senza sfondo. */}
        <i className="fbar__fill" style={{ width: `max(${Math.round(quota * 100)}%, 2.25rem)` }}>
          <span className="fbar__valore">{valore}</span>
        </i>
      </div>
    </div>
  );
}

/**
 * Le schede accanto al tablet.
 *
 * SOLO FATTI DI CAMPIONATO, dal 20 novembre 2026. C'era "Pronostici
 * indovinati", la quota di esiti piu' probabili usciti giornata per giornata:
 * un numero vero, ma letto da solo in una vetrina sembrava una promessa di
 * vincita, e il modello e' misurato come indistinguibile dal mercato (CLAUDE.md).
 * Al suo posto il miglior attacco: un dato che non chiede di sapere cos'e' un
 * modello per essere letto bene.
 */
function Floaters({ table, scorers }: { table: StandingRow[]; scorers: Scorer[] }) {
  const attacco = [...table]
    .sort((a, b) => b.goals_for - a.goals_for || a.position - b.position)
    .slice(0, 3);
  const golMax = Math.max(1, ...attacco.map((r) => r.goals_for));
  const bomber = scorers.slice(0, 3);
  const most = Math.max(1, ...bomber.map((s) => s.goals));
  const top = table.slice(0, 2);

  return (
    <div className="floaters">
      {attacco.length > 0 && (
        <div className="floater">
          <p className="floater__title">Miglior attacco</p>
          <span className="floater__sub">gol segnati in campionato</span>
          <div className="fbars">
            {attacco.map((r, i) => (
              <Barra key={r.team} nome={r.team} valore={r.goals_for} quota={r.goals_for / golMax}
                dettaglio={r.played > 0 ? `${media(r.goals_for / r.played)} a partita` : undefined}
                primo={i === 0} />
            ))}
          </div>
        </div>
      )}

      {bomber.length > 0 && (
        <div className="floater">
          <p className="floater__title">Capocannonieri</p>
          <span className="floater__sub">gol in campionato</span>
          <div className="fbars">
            {bomber.map((s, i) => (
              <Barra key={`${s.player}-${s.team}`} nome={s.player.split(" ").at(-1) ?? s.player}
                titolo={`${s.player} (${s.team})`} dettaglio={s.team}
                valore={s.goals} quota={s.goals / most} primo={i === 0} />
            ))}
          </div>
        </div>
      )}

      {/* Trend e forma: la SEQUENZA dei risultati, non i totali della
          classifica. Quattro vittorie non dicono se la squadra sta salendo.

          `form ?? []` non e' pignoleria: il tipo TypeScript garantisce il campo
          a compile-time, ma l'API e' un confine di rete e puo' rispondere un
          processo piu' vecchio del frontend. Senza la guardia, un campo assente
          fa esplodere il componente e con lui tutta la pagina. */}
      <div className="floater">
        <p className="floater__title">Chi va più forte</p>
        <span className="floater__sub">le prime due, ultime partite</span>
        <div className="fform">
          {top.map((row) => (
            <div className="fform__riga" key={row.team}>
              <div className="fform__head">
                <span className="fform__team">{row.team}</span>
                <span className="fform__punti">{row.points} pt</span>
              </div>
              {/* La lettera dentro la pillola: con il solo colore, verde e
                  corallo sono la stessa cosa per chi non distingue il rosso dal
                  verde — circa un uomo su dodici. */}
              <div className="fform__pillole">
                {(row.form ?? []).map((result, index) => (
                  <span
                    key={`${row.team}-${index}`}
                    className={`fform__pillola fform__pillola--${result.toLowerCase()}`}
                    title={`${row.team}: ${PAROLA[result] ?? result}`}
                  >
                    {LETTERA[result] ?? result}
                  </span>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function Hero() {
  const season = useApi(() => api.season(), []);
  const rounds = useApi(() => api.rounds(), []);
  const standings = useApi(() => api.standings(), []);
  const players = useApi(() => api.players(3), []);
  const hits = useApi(() => api.marketHits(), []);
  const indovinati = (hits.data?.markets ?? []).reduce(
    (acc, m) => ({ presi: acc.presi + m.hits, su: acc.su + m.resolved }),
    { presi: 0, su: 0 },
  );
  // Gol per partita in campionato: la somma dei gol fatti di tutte le squadre
  // conta ogni gol una volta sola, e `matches_played` sono le partite.
  const golPartita = standings.data && standings.data.matches_played > 0
    ? standings.data.table.reduce((acc, r) => acc + r.goals_for, 0) / standings.data.matches_played
    : null;
  const giornateChiuse = (rounds.data ?? []).filter((r) => r.closed).length;

  // Durante la verifica della sessione si parte come anonimi: i dati pubblici
  // compaiono subito, e se l'accesso c'e' la vetrina passa alla prossima
  // giornata un istante dopo. Aspettare la verifica lascerebbe tutti davanti
  // a uno scheletro, anche chi non ha mai fatto l'accesso.
  const { can } = useAuth();
  const round = showcaseRound(rounds.data, can("picks:read"));
  const matches = useApi<Match[] | null>(
    () => (round ? api.roundMatches(round.matchday) : Promise.resolve(null)),
    [round?.matchday],
  );

  const picks = useApi(() => api.picks(), []);
  // IL MODELLO AI IN VETRINA (2 dicembre 2026): probabilita' e selezione delle
  // card vengono dal LightGBM, il prodotto. Dove l'AI non ha la partita (una
  // giornata su cui non ha girato, o una non giocata per chi non e' abbonato)
  // resta il classico: meglio un numero dell'altro modello che una card vuota.
  const ai = useApi<MLRound | null>(
    () => (round ? api.ml(round.matchday) : Promise.resolve(null)),
    [round?.matchday],
  );
  const picksAi = useApi(() => api.picksMl(), []);
  const aiPerPartita = new Map((ai.data?.matches ?? []).map((m) => [chiavePartita(m), m]));

  const list = (matches.data ?? []).map((m) => {
    const x = aiPerPartita.get(chiavePartita(m));
    return x ? conModelloAi(m, x) : m;
  });
  const head = list[0] ?? null;
  const cards = list.slice(0, 3);

  // La selezione del modello per ogni partita in vetrina. E' `picks`, non la
  // banda regolabile della dashboard: qui non c'e' nessuna soglia da scegliere,
  // e mostrare una lettura secondaria come se fosse la linea del progetto
  // sarebbe il modo piu' rapido di far misurare al track record una cosa e
  // raccontarne un'altra.
  const selezioniClassico = new Map(
    (picks.data?.with_min_odds ?? []).map((s) => [`${s.home_team}-${s.away_team}`, s]),
  );
  const selezioniAi = new Map(
    (picksAi.data?.with_min_odds ?? []).map((s) => [`${s.home_team}-${s.away_team}`, s]),
  );
  // Di chi e' la card: dell'AI se l'AI ha la partita, altrimenti del classico.
  // Mai la selezione di un modello con l'etichetta dell'altro.
  const selezione = (match: Match) => {
    const k = `${match.home_team}-${match.away_team}`;
    return aiPerPartita.has(chiavePartita(match))
      ? { s: selezioniAi.get(k), ai: true }
      : { s: selezioniClassico.get(k), ai: false };
  };

  // Il titolo segue lo stato della giornata mostrata: finche' non e' chiusa,
  // "la scorsa giornata" e' semplicemente falso — le schede dicono "risultato
  // in attesa" due righe sotto.
  const titolo = round?.closed ? "La scorsa giornata" : "La prossima giornata";

  return (
    <>
      {/* FUORI DA `.hero`, e non per ordine. La testata e' `sticky`, e un
          elemento sticky resta incollato solo dentro il suo contenitore:
          dentro la hero (che per di piu' ha `overflow: hidden`) spariva
          appena la hero usciva dallo schermo. */}
      <Masthead current="hero" />

      <div className="hero">

        <div className="wrap hero__grid" id="contenuto" tabIndex={-1}>
          <div>
            <span className="pill-label">analisi e previsioni · serie a</span>

            <h1>
              La Serie A
              <br />
              ha un nuovo
              <br />
              <em>punto di vista.</em>
            </h1>

            <p className="hero__lead">
              Il modello AI di MatchPoint è un LightGBM che analizza le statistiche
              di ogni partita: xG, tiri e tiri in porta, pressing (PPDA), azioni
              pericolose, punti attesi e la forma di ogni squadra. Ogni previsione
              è registrata prima del calcio d'inizio, e l'errore è pubblico.
            </p>

            <Link className="cta" to="/dashboard">
              Esplora le partite
              <span className="cta__arrow" aria-hidden="true">
                →
              </span>
            </Link>

            {/* TRE NUMERI CHE CHIUNQUE LEGGE, E NESSUNO SEMBRA UN RENDIMENTO
                (20 novembre 2026). Qui c'erano "pronostici indovinati" e
                "selezioni vinte": esatti, ma in prima pagina e senza contesto
                un "80% vinte" si legge come una promessa di vincita, mentre il
                valore atteso contro il book e' negativo (CLAUDE.md). Sono scesi
                nella sezione «quante ne indovina», accanto al metro per
                leggerli. Qui restano fatti: quante partite, quanti gol, quante
                giornate gia' misurate in pubblico. */}
            <div className="figures" style={{ marginTop: "var(--s7)" }}>
              <div className="figure">
                <span className="figure__label">partite previste</span>
                <span className="figure__value">
                  {season.loading ? <Skeleton width="3rem" /> : season.data?.matches_predicted}
                </span>
                <span className="figure__note">
                  {season.data ? `${season.data.matches_resolved} già giocate` : ""}
                </span>
              </div>
              <div className="figure">
                <span className="figure__label">gol a partita</span>
                <span className="figure__value">
                  {standings.loading ? (
                    <Skeleton width="3rem" />
                  ) : golPartita !== null ? (
                    media(golPartita)
                  ) : (
                    "–"
                  )}
                </span>
                <span className="figure__note">
                  {standings.data ? `Serie A, ${standings.data.matches_played} partite` : ""}
                </span>
              </div>
              <div className="figure">
                <span className="figure__label">giornate chiuse</span>
                <span className="figure__value">
                  {rounds.loading ? <Skeleton width="3rem" /> : giornateChiuse}
                </span>
                <span className="figure__note">
                  {giornateChiuse > 0 ? (
                    <a className="link-mint" href="#statistiche">errore pubblico</a>
                  ) : (
                    ""
                  )}
                </span>
              </div>
            </div>
          </div>

          <div className="stage">
            <div className="device">
              <div className="device__brand">
                <img className="device__logo" src="/Logo_NoName.png" alt="" width={331} height={333} />
                <span>
                  Match<em>Point</em>
                </span>
              </div>

              {/* NIENTE FINTO CAMPO DI RICERCA. Prima qui c'era "Cerca una
                  squadra o una partita…" con la lente: aveva l'aspetto di un
                  input ed era un link, quindi prometteva una ricerca che non
                  esiste. Al suo posto lo stato vero della giornata, che e'
                  quello che chi arriva vuole sapere per primo. */}
              <Link className="device__status" to="/dashboard">
                <span className="device__dot" aria-hidden="true" />
                <span className="device__status-text">
                  {round ? (
                    <>
                      {/* Corta di proposito: con anche lo stato ("predetta in
                          parte") la riga finiva troncata a "9 in re…", e un
                          dato mozzato e' peggio di un dato in meno. Lo stato
                          e' nel titolo della dashboard, un clic piu' in la'. */}
                      Giornata {round.matchday} · {list.length} previsioni
                    </>
                  ) : (
                    "Serie A"
                  )}
                </span>
                <span className="device__status-go" aria-hidden="true">
                  Apri →
                </span>
              </Link>

              {head ? (
                <>
                  <div className="device__feature">
                    <span className="device__label">
                      {round?.closed ? "Ultima giornata chiusa" : "Prossima partita"}
                    </span>
                    <div className="device__teams">
                      {head.home_team} <em>vs</em> {head.away_team}
                    </div>
                    <div className="device__when">
                      {localTime(head.kickoff_utc)} · Serie A
                    </div>

                    <OddsRow match={head} />
                    <Link className="device__cta" to="/dashboard">
                      Vedi analisi completa →
                    </Link>
                  </div>

                  <div className="device__section">
                    <span className="device__label">
                      Le partite della giornata {round?.matchday ?? ""}
                    </span>
                    <div className="device__list">
                      {/* Le etichette 1 X 2 una volta sola, in testa: ripetute
                          su ogni riga raddoppiavano le righe di testo senza
                          dire niente di nuovo. */}
                      <div className="device__row device__row--head" aria-hidden="true">
                        <span />
                        <span className="device__probs">
                          <span className="device__prob"><i>1</i></span>
                          <span className="device__prob"><i>X</i></span>
                          <span className="device__prob"><i>2</i></span>
                        </span>
                      </div>
                      {list.slice(1, 5).map((match) => (
                        <div className="device__row" key={`${match.home_team}-${match.away_team}`}>
                          {/* Niente stemmi: sono marchi registrati, e i nomi
                              bastano a riconoscere la partita. */}
                          <span className="device__match">
                            {match.home_team} – {match.away_team}
                          </span>
                          <span className="device__probs">
                            {(
                              [
                                ["H", "1", match.p_home],
                                ["D", "X", match.p_draw],
                                ["A", "2", match.p_away],
                              ] as Array<["H" | "D" | "A", string, number | null]>
                            ).map(([code, label, value]) => (
                              <span
                                key={code}
                                className={`device__prob${
                                  code === match.predicted_outcome ? " device__prob--on" : ""
                                }`}
                              >
                                <b aria-label={`${label}: ${prob(value)}`}>{prob(value)}</b>
                              </span>
                            ))}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              ) : rounds.loading || matches.loading ? (
                <div className="device__teams">
                  <Skeleton width="11rem" />
                </div>
              ) : (
                // Caricato e vuoto non e' "sto caricando": uno scheletro che
                // non finisce mai sembra un sito rotto.
                <div className="device__when">Nessuna partita da mostrare.</div>
              )}
            </div>

            {/* Le schede laterali sono decorative rispetto al messaggio della
                pagina: se il loro dato manca, spariscono senza portarsi via
                il titolo e la chiamata all'azione. */}
            <ErrorBoundary label="schede laterali">
              {standings.data && (
                <Floaters
                  table={standings.data.table}
                  scorers={players.data?.scorers ?? []}
                />
              )}
            </ErrorBoundary>
          </div>
        </div>
      </div>

      <HowItWorks match={head} />

      <main className="wrap">
        <section className="section" id="statistiche">
          {rounds.error && (
            <ErrorState error={rounds.error} what="I dati non sono raggiungibili." />
          )}

           <div className="showcase__label" id="partite" aria-hidden="true" style={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
              <Eyebrow>partite in evidenza</Eyebrow>
              <h2>{titolo}</h2>
              <p className="lead" style={{ maxWidth: "600px" }}>
                Le partite con le previsioni registrate, con le probabilità e la
                selezione che il modello ha scritto prima del calcio d'inizio.
              </p>
              <Link className="link-mint" to="/dashboard"  style={{ alignSelf: "flex-start", gap: "1rem" }}>
                Vedi tutte le partite →
              </Link>
            </div>


          <div className="showcase">
            {cards.map((match) => (
              <article className="matchcard" key={`${match.home_team}-${match.away_team}`}>
                <div className="matchcard__head">
                  Serie A · {localTime(match.kickoff_utc)}
                </div>
                <div className="matchcard__body">
                  <div className="matchcard__teams">
                    <span className="matchcard__team">
                      <span className="matchcard__name">{match.home_team}</span>
                    </span>
                    <span className="matchcard__vs">vs</span>
                    <span className="matchcard__team">
                      <span className="matchcard__name">{match.away_team}</span>
                    </span>
                  </div>

                  <OddsRow match={match} compact />

                  {/* La selezione del modello AI su questa partita, con il suo esito.
                      Indovinata: in evidenza, con il risultato accanto. Sbagliata:
                      nessuna evidenza, resta il risultato (scelta del 2/12/2026).
                      Probabilita' e QUOTA EQUA, il prezzo a valore atteso zero. */}
                  {(() => {
                    const { s, ai: daAi } = selezione(match);
                    if (!s) return null;
                    const presa = s.won === true;
                    return (
                      <span className={`matchcard__pick${presa ? " matchcard__pick--ok" : ""}`}>
                        <span className="matchcard__pick-key">
                          {daAi ? "Selezione AI" : "Selezione"}
                        </span>
                        <span className="matchcard__pick-val">{s.market_label}</span>
                        <span className="matchcard__pick-odds">
                          {prob(s.probability)} · quota equa {s.fair_odds.toFixed(2)}
                        </span>
                        {presa && (
                          <span className="matchcard__hit">
                            <span aria-hidden="true">✓</span> Indovinata · finita{" "}
                            {match.goals_home}–{match.goals_away}
                          </span>
                        )}
                      </span>
                    );
                  })()}

                  <Link className="matchcard__cta" to="/dashboard">
                    Vedi analisi →
                  </Link>

                  {/* "Da giocare" si leggeva come "da fare": sembrava che
                      mancasse la previsione, proprio sotto la previsione. La
                      riga dice quando e' stata scritta — l'unica cosa che la
                      rende verificabile — e che si aspetta il risultato. */}
                  <span className="matchcard__note">
                    {match.goals_home !== null && match.goals_away !== null ? (
                      `finita ${match.goals_home}–${match.goals_away}${
                        match.status === "played" ? " · provvisorio" : ""}`
                    ) : (
                      <>
                        <span className="matchcard__ok" aria-hidden="true">✓</span> previsione
                        del {localTime(match.timestamp_prediction)} · risultato in attesa
                      </>
                    )}
                  </span>
                </div>
              </article>
            ))}

            <div className="side-card">
              <div className="side-card__head">
                <h3>Classifica Serie A</h3>
                <Link className="link-mint" to="/dashboard">
                  completa →
                </Link>
              </div>
              <ErrorBoundary
                label="classifica"
                fallback={<p className="state">Classifica non disponibile.</p>}
              >
                <StandingsPanel limit={5} />
              </ErrorBoundary>
            </div>
          </div>
        </section>

        {/* DUE LETTORI, UN SOLO PRODOTTO. Chi legge questa pagina o vuole
            numeri verificabili o vuole giocarci: sono due aspettative diverse
            sullo stesso dato, e nasconderne una fa perdere l'altro. Quello
            che NON cambia fra le due colonne e' il contenuto — probabilita',
            quota equa, errore misurato — perche' un prodotto che promette
            valore atteso a chi scommette mentirebbe sui propri numeri: su
            1140 partite fuori campione le giocate a valore positivo contro
            B365 sono zero su 3420. */}
        {hits.data && hits.data.matches > 0 && (
          <section className="section" id="indovinati" style={{ paddingTop: 0 }}>
            <Eyebrow>quante ne indovina</Eyebrow>
            <h2>Mercato per mercato.</h2>
            <p className="lead" style={{ maxWidth: "640px" }}>
              Su {hits.data.matches} partite delle giornate chiuse, quante volte è
              uscito l'esito che il modello dava più probabile. Sotto ogni numero
              c'è quanto spesso quell'esito capita comunque: è il metro per
              leggerlo. Nelle 1140 partite di prova l'1X2 è stato indovinato il{" "}
              {prob(INDOVINATE_TEST)} delle volte.
            </p>
            {/* I DUE NUMERI CHE STAVANO IN PRIMA PAGINA, qui con il loro metro
                accanto. Vincere spesso e' il comportamento ATTESO di chi sceglie
                l'esito piu' probabile, ed e' detto sotto: senza quella riga,
                "80% vinte" e' la frase di chi vende pronostici. */}
            <div className="figures indovinati__figures">
              <div className="figure">
                <span className="figure__label">pronostici indovinati</span>
                <span className="figure__value">
                  {indovinati.su > 0 ? prob(indovinati.presi / indovinati.su) : "–"}
                </span>
                <span className="figure__note">
                  {indovinati.su > 0
                    ? `${indovinati.presi} su ${indovinati.su} · ${hits.data.markets.length} mercati`
                    : ""}
                </span>
              </div>
              <div className="figure">
                <span className="figure__label">selezioni vinte</span>
                <span className="figure__value">
                  {picks.loading ? (
                    <Skeleton width="4rem" />
                  ) : picks.data && picks.data.with_min_odds_resolved > 0 ? (
                    prob(picks.data.with_min_odds_won / picks.data.with_min_odds_resolved)
                  ) : (
                    "–"
                  )}
                </span>
                <span className="figure__note">
                  {picks.data && picks.data.with_min_odds_resolved > 0
                    ? `${picks.data.with_min_odds_won} su ${picks.data.with_min_odds_resolved} · quota da ${num(picks.data.min_odds, 2)}`
                    : ""}
                </span>
              </div>
            </div>
            <p className="indovinati__metro">
              Vincono spesso perché sono gli esiti più probabili, e per lo stesso
              motivo pagano poco: il margine del bookmaker resta tutto. Su 1140
              partite di prova nessuna giocata aveva valore atteso positivo.
              Vincere spesso non vuol dire guadagnare.
            </p>
            <ErrorBoundary label="mercati indovinati">
              <MarketHitsPanel data={hits.data} />
            </ErrorBoundary>
          </section>
        )}

        <section className="section" id="per-chi" style={{ paddingTop: 0 }}>
          <Eyebrow>per chi e'</Eyebrow>
          <h2>Due modi di leggerlo.</h2>

          <div className="audience">
            <article className="audience__card">
              <h3>Se ti interessano i numeri</h3>
              <p>
                Ogni previsione e' registrata prima del calcio d'inizio e non si
                riscrive mai. Trovi l'RPS giornata per giornata, il confronto
                fra il modello AI e il mercato sulle stesse partite, e il metodo
                scritto per intero: LightGBM sulle statistiche, matrice dei
                risultati esatti, walk-forward per giornata.
              </p>
              <ul className="audience__list">
                <li>Track record pubblico, errori compresi</li>
                <li>Il riferimento e' il mercato, non una baseline comoda</li>
                <li>Quando il campione e' troppo piccolo, lo diciamo</li>
              </ul>
            </article>

            <article className="audience__card">
              <h3>Se ci giochi</h3>
              <p>
                Per ogni partita trovi la probabilita' di ogni mercato e la{" "}
                <strong>quota equa</strong>, cioe' il prezzo a cui la giocata
                andrebbe in pari. Serve a confrontarla con quella del tuo book:
                se paga meno, stai pagando margine.
              </p>
              <ul className="audience__list">
                <li>1X2, doppia chance, Over/Under, Goal/No Goal</li>
                <li>Quota equa accanto a ogni selezione</li>
                <li>
                  Nessun valore atteso, nessuno stake consigliato: misurato, non
                  c'e' vantaggio da vendere
                </li>
              </ul>
            </article>
          </div>
        </section>

        <section className="section" id="faq" style={{ paddingTop: 0 }}>
          <Eyebrow>domande</Eyebrow>
          <h2>Quello che conviene sapere</h2>

          <div className="faq" style={{ marginTop: "var(--s5)" }}>
            <div className="faq__item">
              <h3>Batte i bookmaker?</h3>
              <p>
                No, e non lo nasconde. Il modello AI ricava le sue probabilità
                dalle statistiche, senza guardare le quote: su 1140 partite fuori
                campione sbaglia ancora un po' più del mercato. Serve a leggere le
                partite, non a battere il banco. Le selezioni vincono spesso
                perché sono le più probabili, e quindi pagano poco: vincere
                spesso non vuol dire guadagnare.
              </p>
            </div>
            <div className="faq__item">
              <h3>Quante partite indovina?</h3>
              <p>
                Dipende dal mercato: i numeri sono nella sezione «quante ne
                indovina», qui sopra. Sull'1X2 circa una su due, ed è normale:
                nel calcio il favorito perde o pareggia spesso. Nelle 1140 partite di prova il risultato più
                probabile è uscito il {prob(INDOVINATE_TEST)} delle volte
                {season.data && season.data.hits_denominator > 0
                  ? `; in questa stagione ${season.data.hits} su ${season.data.hits_denominator}.`
                  : "."}{" "}
                Conta di più che le probabilità siano giuste: se dice 70%, deve
                uscire circa sette volte su dieci.
              </p>
            </div>
            <div className="faq__item">
              <h3>Le previsioni cambiano dopo?</h3>
              <p>
                Mai. Il registro è append-only: se le quote si muovono, la riga
                vecchia resta com'è. Un registro che si aggiusta a posteriori non
                misura più niente.
              </p>
            </div>
            <div className="faq__item">
              <h3>Quante partite servono per giudicarlo?</h3>
              <p>
                Più di queste.{" "}
                {season.data && season.data.hits_denominator > 0
                  ? `Finora gli esiti indovinati sono ${ratio(
                      season.data.hits,
                      season.data.hits_denominator,
                    )}, e il campione è troppo piccolo per essere indicativo.`
                  : "Il campione è ancora troppo piccolo per essere indicativo."}
              </p>
            </div>
          </div>

          {/* <aside className="notice" style={{ marginTop: "var(--s6)" }}>
            <span className="notice__label">onestà prima del marketing</span>
            <p>
              Qui non troverai mai un valore atteso, una puntata consigliata o uno
              stake. Il modello <strong>è</strong> la linea di apertura del book con
              il margine tolto: un EV calcolato sulle sue probabilità contro quelle
              stesse quote sarebbe circolare, e misurato vale −5,2% su ogni riga.
              Quota equa e overround sì, quelli descrivono il prezzo.
            </p>
          </aside> */}
        </section>

        {/* LA FIRMA CHIUDE LA PAGINA (20 novembre 2026). Stava in fondo alla
            colonna delle schede accanto al tablet; con le barre nuove la
            colonna e' piu' alta, e la firma usciva dal riquadro della hero
            restando tagliata a "Più dati.". Qui ha lo spazio che le serve, ed
            e' l'ultima cosa che si legge prima di entrare. */}
        <section className="section chiusura" aria-label="MatchPoint">
          <p className="signature signature--chiusura">
            Più dati.
            <br />
            Più insight.
            <em>Più MatchPoint.</em>
          </p>
          <Link className="cta" to="/dashboard">
            Esplora le partite
            <span className="cta__arrow" aria-hidden="true">
              →
            </span>
          </Link>
        </section>
      </main>

      <Colophon
        modelVersion={season.data?.model_version ?? null}
      />
    </>
  );
}
