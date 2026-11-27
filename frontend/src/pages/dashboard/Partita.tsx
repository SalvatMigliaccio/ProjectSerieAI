/**
 * La pagina di una partita: previsione espansa, tiri e angoli, forma, assenti.
 *
 * STESSO VOCABOLARIO DELLE ALTRE SCHERMATE, DI PROPOSITO. Etichette `eyebrow`,
 * pannelli `tr`, tabelle `std__table`, il verde come unico accento e i colori
 * 1/X/2 della griglia. Una pagina che si veste diversamente dalle altre sembra
 * un altro prodotto.
 *
 * DUE NATURE DIVERSE, E LA PAGINA LE TIENE SEPARATE. La previsione dei gol
 * (risultati esatti, gol totali) e' M1: i due lambda del registro, la stessa
 * matrice di tutti i mercati. Tiri e angoli vengono da un modello secondario,
 * misurato a parte e mai nel track record; dove non ha battuto le medie, la
 * pagina mostra la media e lo dice. Forma e assenti sono fatti, e M1 non li
 * usa: la nota dell'API e' stampata in fondo.
 *
 * L'URL E' LA PARTITA (`#/dashboard/partita/13/Sassuolo/Napoli`).
 */

import { useState } from "react";
import { useParams } from "react-router-dom";

import { api } from "../../api/client";
import type { Absentee, FormAverages, FormWindow, MLMatch, MatchDetail, TeamForm } from "../../api/types";
import { Eyebrow } from "../../components/Layout";
import { ScreenHeader } from "../../components/ScreenHeader";
import { EmptyState, ErrorState, Loading, SoloAbbonati } from "../../components/States";
import { useApi } from "../../hooks/useApi";
import { localDateTime, num, prob, score } from "../../lib/format";

const LETTERA: Record<string, string> = { W: "V", D: "N", L: "P" };
const ESITO: Record<string, string> = { W: "vittoria", D: "pareggio", L: "sconfitta" };
const ETICHETTA_STAT: Record<string, string> = {
  shots: "Tiri",
  shots_on_target: "Tiri in porta",
  corners: "Calci d'angolo",
};

function giornoBreve(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleDateString("it-IT", { day: "2-digit", month: "2-digit" });
}

/** Il binario sottile della classifica: proporzione, non decorazione. */
function Binario({ quota }: { quota: number }) {
  return (
    <span className="std__track pp-track" aria-hidden="true">
      <i style={{ width: `${Math.max(0, Math.min(1, quota)) * 100}%` }} />
    </span>
  );
}

// --- previsione dei gol ------------------------------------------------------

function Previsione({ detail }: { detail: MatchDetail }) {
  const { match, prediction } = detail;
  const giocata = match.goals_home !== null && match.goals_away !== null;
  if (!prediction) {
    return giocata
      ? <p className="state">Nessuna previsione registrata per questa partita.</p>
      : <SoloAbbonati />;
  }

  const esiti: Array<[string, number | null, string, string]> = [
    ["1", match.p_home, "var(--cat-1)", "H"],
    ["X", match.p_draw, "var(--cat-x)", "D"],
    ["2", match.p_away, "var(--cat-2)", "A"],
  ];
  const maxScore = Math.max(...prediction.scores.map((s) => s.p));
  const maxGol = Math.max(...prediction.total_goals.map((t) => t.p));

  return (
    <div className="tr pp-prev">
      <div className="pp-kpi">
        {esiti.map(([k, p, tono, codice]) => (
          <div key={k} className="pp-kpi__item">
            <span className="tr__label">{k}{match.predicted_outcome === codice && " · più probabile"}</span>
            <span className="pp-kpi__value num">{prob(p)}</span>
            <span className="pick__bar"><i style={{ width: `${(p ?? 0) * 100}%`, background: tono }} /></span>
          </div>
        ))}
        <div className="pp-kpi__item">
          <span className="tr__label">gol attesi</span>
          <span className="pp-kpi__value num">{num(match.lambda_home)} – {num(match.lambda_away)}</span>
          <span className="tr__note">casa – trasferta</span>
        </div>
      </div>

      <div className="pp-due">
        <table className="std__table pp-table">
          <thead>
            <tr><th>Risultato esatto</th><th className="right">Probabilità</th></tr>
          </thead>
          <tbody>
            {prediction.scores.map((s) => {
              const uscito = giocata && s.home === match.goals_home && s.away === match.goals_away;
              return (
                <tr key={`${s.home}-${s.away}`} className={uscito ? "is-fav" : undefined}>
                  <td>
                    <span className="std__name num">{s.home}-{s.away}{uscito && " · uscito"}</span>
                    <Binario quota={s.p / maxScore} />
                  </td>
                  <td className="right num">{prob(s.p)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>

        {/* Un istogramma e non una tabella: la forma della distribuzione
            (dove sta il picco, quanto pesa la coda) e' la cosa da leggere. */}
        <div className="pp-gol">
          <span className="pp-gol__title">Gol totali</span>
          <div className="pp-bars" role="list">
            {prediction.total_goals.map((t) => (
              <div key={t.goals} role="listitem" aria-label={`${t.goals} gol: ${prob(t.p)}`}
                   className={`pp-bar${t.p === maxGol ? " is-moda" : ""}`}>
                <span className="pp-bar__v num">{prob(t.p)}</span>
                <span className="pp-bar__track">
                  <i style={{ height: `${(t.p / maxGol) * 100}%` }} />
                </span>
                <span className="pp-bar__k num">{t.goals}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

// --- modello classico e modello AI --------------------------------------------

/** I mercati del confronto, nell'ordine in cui si leggono. */
const CONFRONTO: Array<[string, string]> = [
  ["1", "1"], ["X", "X"], ["2", "2"],
  ["over 2.5", "Over 2.5"], ["under 2.5", "Under 2.5"],
  ["gol-gol", "Gol"], ["no gol", "No gol"],
];

function Confronto({ ai, certificata }: { ai: MLMatch | undefined; certificata: boolean }) {
  if (!ai) {
    return (
      <p className="state">
        Il modello AI non ha ancora una previsione per questa partita.
      </p>
    );
  }
  const per = new Map(ai.markets.map((m) => [m.market, m]));
  return (
    <div className="tr">
      <table className="std__table pp-table">
        <thead>
          <tr>
            <th>Mercato</th>
            <th className="right">Classico</th>
            <th className="right">AI</th>
            <th className="right">AI − classico</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><span className="std__name">Gol attesi</span></td>
            <td className="right num">{num(ai.lambda_home_market)} – {num(ai.lambda_away_market)}</td>
            <td className="right num">{num(ai.lambda_home_ml)} – {num(ai.lambda_away_ml)}</td>
            <td className="right num muted">
              {`${ai.lambda_home_ml - ai.lambda_home_market >= 0 ? "+" : ""}${num(ai.lambda_home_ml - ai.lambda_home_market)}`}
              {" / "}
              {`${ai.lambda_away_ml - ai.lambda_away_market >= 0 ? "+" : ""}${num(ai.lambda_away_ml - ai.lambda_away_market)}`}
            </td>
          </tr>
          {CONFRONTO.map(([chiave, etichetta]) => {
            const m = per.get(chiave);
            if (!m) return null;
            const punti = (m.p_ml - m.p_market) * 100;
            return (
              <tr key={chiave}>
                <td><span className="std__name">{etichetta}</span></td>
                <td className="right num">{prob(m.p_market)}</td>
                <td className={`right num${m.pick ? " pp-scelta" : ""}`}>{prob(m.p_ml)}</td>
                <td className={`right num ${Math.abs(punti) < 0.5 ? "muted" : punti > 0 ? "pp-su" : "pp-giu"}`}>
                  {Math.abs(punti) < 0.05 ? "=" : `${punti > 0 ? "+" : ""}${punti.toFixed(1)} pt`}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="tr__note">
        Il classico sono le quote di apertura senza margine; l'AI guarda solo i
        dati di gioco delle squadre, senza quote. In grassetto l'esito che l'AI
        ritiene più probabile per ogni mercato.
        {certificata && " Previsione AI registrata prima del fischio: conta nel suo track record."}
      </p>
    </div>
  );
}

// --- tiri e angoli -----------------------------------------------------------

function TiriAngoli({ detail }: { detail: MatchDetail }) {
  const { team_stats: righe, match } = detail;
  if (!righe || righe.length === 0) {
    return <p className="state">Nessun dato su tiri e angoli per questa partita.</p>;
  }
  const previste = righe.some((r) => r.source === "model");
  return (
    <div className="tr">
      <table className="std__table pp-table">
        <thead>
          <tr>
            <th />
            <th className="right">{match.home_team}</th>
            <th className="right">{match.away_team}</th>
            <th className="right">Fonte</th>
          </tr>
        </thead>
        <tbody>
          {righe.map((r) => (
            <tr key={r.stat}>
              <td><span className="std__name">{ETICHETTA_STAT[r.stat] ?? r.stat}</span></td>
              <td className="right num">{num(r.home, 1)}</td>
              <td className="right num">{num(r.away, 1)}</td>
              <td className="right small muted">{r.source === "model" ? "modello" : "media ultime 5"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="tr__note">
        {previste
          ? "Valori attesi per la partita da un modello a parte, misurato contro le medie delle squadre. Non fa parte del track record."
          : "Medie delle ultime partite: il modello per tiri e angoli non ha battuto queste medie, quindi qui non c'è una previsione."}
      </p>
    </div>
  );
}

// --- forma ---------------------------------------------------------------------

const RIGHE: Array<[string, keyof FormAverages, number]> = [
  ["Gol fatti", "goals_for", 1],
  ["Gol subiti", "goals_against", 1],
  ["xG prodotti", "xg_for", 2],
  ["xG concessi", "xg_against", 2],
  ["Tiri", "shots_for", 1],
  ["Tiri concessi", "shots_against", 1],
  ["Tiri in porta", "shots_on_target_for", 1],
  ["Angoli a favore", "corners_for", 1],
  ["Angoli contro", "corners_against", 1],
  ["PPDA (basso = più pressing)", "ppda", 1],
];

function Pallini({ w }: { w: FormWindow }) {
  if (w.n === 0) return <span className="faint">–</span>;
  return (
    <span className="std__form">
      {w.matches.map((m, i) => (
        <span
          key={`${m.date}-${i}`}
          className={`std__pip std__pip--${m.outcome.toLowerCase()}`}
          title={`${giornoBreve(m.date)} ${m.venue === "H" ? "in casa" : "fuori"} con ${m.opponent}: ${
            m.goals_for}-${m.goals_against} (${ESITO[m.outcome] ?? m.outcome})`}
        >
          {LETTERA[m.outcome] ?? m.outcome}
        </span>
      ))}
    </span>
  );
}

function Forma({ casa, fuori }: { casa: TeamForm; fuori: TeamForm }) {
  const [finestra, setFinestra] = useState<"overall" | "at_venue">("overall");
  const wc = casa[finestra];
  const wf = fuori[finestra];
  const fino = [...new Set([wc.data_through, wf.data_through].filter(Boolean).map(giornoBreve))];

  return (
    <div className="tr">
      <div className="filters pp-filters">
        <button type="button" className="filter" aria-pressed={finestra === "overall"}
                onClick={() => setFinestra("overall")}>Ultime 5</button>
        <button type="button" className="filter" aria-pressed={finestra === "at_venue"}
                onClick={() => setFinestra("at_venue")}>
          {casa.team} in casa, {fuori.team} fuori
        </button>
      </div>
      <table className="std__table pp-table">
        <thead>
          <tr>
            <th>Media per partita</th>
            <th className="right">{casa.team}</th>
            <th className="right">{fuori.team}</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td><span className="std__name">Risultati</span></td>
            <td className="right"><Pallini w={wc} /> <span className="small muted num">{wc.points} pt</span></td>
            <td className="right"><Pallini w={wf} /> <span className="small muted num">{wf.points} pt</span></td>
          </tr>
          {RIGHE.map(([etichetta, chiave, cifre]) => (
            <tr key={chiave}>
              <td><span className="std__name">{etichetta}</span></td>
              <td className="right num">{num(wc.averages[chiave], cifre)}</td>
              <td className="right num">{num(wf.averages[chiave], cifre)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="tr__note">
        Partite di campionato prima di questa, anche a cavallo di due stagioni
        {fino.length > 0 && <>; dati fino al {fino.join(" e al ")}</>}.
      </p>
    </div>
  );
}

// --- assenti ---------------------------------------------------------------

function ListaAssenti({ team, lista }: { team: string; lista: Absentee[] }) {
  return (
    <table className="std__table pp-table">
      <thead>
        <tr><th>{team}</th><th className="right">{lista.length}</th></tr>
      </thead>
      <tbody>
        {lista.length === 0 ? (
          <tr><td colSpan={2} className="muted small">Nessun assente segnalato finora.</td></tr>
        ) : (
          lista.map((a) => (
            <tr key={a.player}>
              <td><span className="std__name">{a.player}</span></td>
              <td className={`right small ${a.doubtful ? "pp-dubbio" : "pp-fuori"}`}>
                {a.reason_label ?? a.reason ?? "assente"}
              </td>
            </tr>
          ))
        )}
      </tbody>
    </table>
  );
}

function Assenti({ detail }: { detail: MatchDetail }) {
  const { absentees, match } = detail;
  if (!absentees.available) {
    return (
      <p className="state">
        Lista degli assenti non disponibile: si scarica solo per il turno in arrivo.
      </p>
    );
  }
  return (
    <div className="tr pp-due">
      <ListaAssenti team={match.home_team} lista={absentees.home} />
      <ListaAssenti team={match.away_team} lista={absentees.away} />
    </div>
  );
}

// --- pagina --------------------------------------------------------------------

export function Partita() {
  const { giornata, casa, fuori } = useParams();
  const matchday = Number(giornata);
  const valida = Number.isInteger(matchday) && matchday > 0 && !!casa && !!fuori;
  const detail = useApi(
    () => (valida ? api.matchDetail(matchday, casa!, fuori!) : Promise.resolve(null)),
    [matchday, casa, fuori],
  );
  const ai = useApi(
    () => (valida ? api.ml(matchday) : Promise.resolve(null)),
    [matchday],
  );
  const aiPartita = ai.data?.matches.find((x) => x.home_team === casa && x.away_team === fuori);
  const back = {
    to: valida ? `/dashboard?g=${matchday}` : "/dashboard",
    label: valida ? `Torna alla giornata ${matchday}` : "Torna alla giornata",
  };

  if (!valida) return <EmptyState>Indirizzo della partita non valido.</EmptyState>;
  if (detail.loading) return <Loading what="carico la partita…" />;
  if (detail.error) return <ErrorState error={detail.error} what="Partita non disponibile." />;
  if (!detail.data) {
    return (
      <>
        <ScreenHeader back={back} title={`${casa} – ${fuori}`} />
        <EmptyState>Nessuna previsione registrata per questa partita.</EmptyState>
      </>
    );
  }

  const d = detail.data;
  const m = d.match;
  const giocata = m.goals_home !== null && m.goals_away !== null;

  return (
    <>
      <ScreenHeader
        back={back}
        title={`${m.home_team} – ${m.away_team}`}
        badge={giocata ? <span className="score-chip">{score(m.goals_home, m.goals_away)}</span> : undefined}
        subtitle={`Giornata ${m.matchday} · ${localDateTime(m.kickoff_utc ?? m.match_date)}`}
      />

      <div className="pp">
        <section>
          <Eyebrow>la previsione</Eyebrow>
          <Previsione detail={d} />
        </section>

        <section>
          <Eyebrow>modello classico e modello AI</Eyebrow>
          {ai.loading
            ? <Loading what="carico il modello AI…" />
            : <Confronto ai={aiPartita} certificata={ai.data?.certified ?? false} />}
        </section>

        <section>
          <Eyebrow>tiri e angoli</Eyebrow>
          <TiriAngoli detail={d} />
        </section>

        <section>
          <Eyebrow>forma</Eyebrow>
          <Forma casa={d.form_home} fuori={d.form_away} />
        </section>

        <section>
          <Eyebrow>assenti</Eyebrow>
          <Assenti detail={d} />
        </section>

        <p className="small faint">{d.context_note}</p>
      </div>
    </>
  );
}
