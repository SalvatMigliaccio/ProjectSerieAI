/**
 * I tipi del contratto, ricalcati da `frontend/openapi.json`.
 *
 * PERCHE' SCRITTI A MANO E NON GENERATI. Sono sette risposte e stanno in una
 * schermata: un generatore aggiungerebbe una dipendenza e un passo di build per
 * produrre lo stesso file, e renderebbe piu' difficile annotare — come qui
 * sotto — quali campi sono nullable e perche'. Se un giorno gli endpoint
 * diventassero venti, `openapi-typescript` fa esattamente questo lavoro.
 *
 * LA REGOLA CHE QUESTI TIPI IMPONGONO. Tutto cio' che l'API puo' non avere e'
 * `| null`, e TypeScript obbliga a gestirlo: e' la ragione per cui un `rps`
 * mancante non puo' diventare `0` per distrazione. Uno zero li' sarebbe una
 * previsione perfetta, cioe' il contrario di "non lo sappiamo ancora".
 */

/** predicted: in registro, non giocata — played: giocata, risultato
 *  PROVVISORIO, giornata non ancora chiusa (niente metriche) — resolved:
 *  giocata e archiviata — invalid: giocata, ma la previsione fu scritta dopo
 *  il fischio. */
export type MatchStatus = "predicted" | "played" | "resolved" | "invalid";

export type RoundStatus =
  | "future"
  | "open"
  | "predicted"
  | "partially_predicted"
  | "played"
  | "closed";

export type Outcome = "H" | "D" | "A";

export interface Match {
  season: string;
  matchday: number;
  kickoff_utc: string | null;
  match_date: string | null;
  home_team: string;
  away_team: string;
  status: MatchStatus;

  p_home: number | null;
  p_draw: number | null;
  p_away: number | null;
  p_over25: number | null;
  p_btts: number | null;
  lambda_home: number | null;
  lambda_away: number | null;
  predicted_outcome: Outcome | null;

  odds_home: number | null;
  odds_draw: number | null;
  odds_away: number | null;
  odds_source: string | null;
  /** 1/p. Descrittiva: serve a leggere la quota del book, non a consigliarla. */
  fair_odds_home: number | null;
  fair_odds_draw: number | null;
  fair_odds_away: number | null;
  /** Margine del book: somma delle probabilita' implicite meno uno. */
  overround: number | null;

  /** Null finche' la partita non e' giocata. Mai 0. */
  goals_home: number | null;
  goals_away: number | null;
  actual_outcome: Outcome | null;
  /** football-data, understat o fbref. Nullo se non giocata, o se archiviata
   *  prima che la fonte venisse registrata. */
  result_source: string | null;
  correct: boolean | null;
  rps: number | null;

  /** False sulle righe scritte dopo il calcio d'inizio: hanno il risultato,
   *  non le metriche, e restano fuori da ogni media. */
  valid: boolean;
  invalid_reason: string | null;

  timestamp_prediction: string | null;
  model_version: string | null;
}

export interface Round {
  season: string;
  matchday: number;
  first_date: string | null;
  last_date: string | null;
  status: RoundStatus | null;
  matches: number | null;
  matches_with_odds: number | null;
  matches_predicted: number | null;
  matches_played: number | null;
  matches_resolved: number;
  rps: number | null;
  rps_market: number | null;
  closed: boolean;
}

export interface Significance {
  method: "cluster-bootstrap" | "insufficient-rounds" | null;
  rounds: number;
  matches: number;
  tolerance: number;
  half_width: number | null;
  rounds_needed: number | null;
  rounds_missing: number | null;
}

export interface SeasonSummary {
  season: string;
  updated_at: string | null;
  model_version: string;
  rounds_total: number | null;
  rounds_closed: number;
  matches_predicted: number;
  matches_resolved: number;
  matches_invalid: number;
  rps_production: number | null;
  /** 0.1881: il mercato sul test set di 1140 partite. */
  rps_backtest_reference: number;
  /** Numeratore e denominatore separati: una percentuale da sola nasconde
   *  quanto e' piccolo il campione, e qui e' piccolissimo. */
  hits: number;
  hits_denominator: number;
  hit_rate: number | null;
  sample_significant: boolean;
  significance: Significance;
}

export interface RoundPoint {
  matchday: number | null;
  matches: number | null;
  matches_valid: number | null;
  rps: number | null;
  rps_market: number | null;
  accuracy: number | null;
  cumulative_matches: number | null;
  cumulative_rps: number | null;
}

export interface MatchPoint {
  kickoff_utc: string | null;
  match_date: string | null;
  home_team: string | null;
  away_team: string | null;
  rps: number | null;
  cumulative_rps: number | null;
}

export interface CalibrationBin {
  bin: string | null;
  n: number | null;
  expected: number | null;
  observed: number | null;
  ci_low: number | null;
  ci_high: number | null;
}

export interface TrackRecord {
  season: string;
  updated_at: string | null;
  rps_backtest_reference: number;
  by_round: RoundPoint[];
  by_match: MatchPoint[];
  /** Null sotto le 50 previsioni risolte: una curva su sedici punti e' rumore
   *  disegnato bene, e il motivo arriva nel campo qui sotto. */
  calibration: CalibrationBin[] | null;
  calibration_unavailable_reason: string | null;
}

export interface Selection {
  matchday: number;
  kickoff_utc: string | null;
  home_team: string;
  away_team: string;
  /** Nome grezzo: 1X, over 2.5, casa segna… */
  market: string;
  /** Etichetta leggibile: "1X (Como o pari)". */
  market_label: string;
  probability: number;
  /** 1/p: il prezzo a valore atteso zero. Esiste per ogni mercato. */
  fair_odds: number;
  /** Solo l'1X2 ha una quota registrata. Per gli altri mercati il prezzo vero
   *  ce l'ha il tuo book: stimarlo con un margine medio sarebbe inventarlo. */
  book_odds: number | null;
  status: MatchStatus;
  valid: boolean;
  goals_home: number | null;
  goals_away: number | null;
  /** Null finche' la partita non e' giocata. */
  won: boolean | null;
}

export interface StandingRow {
  position: number;
  team: string;
  played: number;
  won: number;
  drawn: number;
  lost: number;
  goals_for: number;
  goals_against: number;
  goal_difference: number;
  points: number;
  /** Ultimi risultati in ordine di data, dal piu' vecchio: W, D, L. Dai totali
   *  non si ricava — la sequenza e' proprio l'informazione che interessa. */
  form: string[];
}

/** La classifica: aritmetica sui risultati, non una previsione. Le due cose
 *  stanno vicine in pagina proprio perche' non vanno confuse. */
export interface Standings {
  season: string;
  matches_played: number;
  teams: number;
  last_match_date: string | null;
  /** Come sono separate le squadre a pari punti: in Serie A contano prima gli
   *  scontri diretti, non la differenza reti. */
  tie_break: string;
  table: StandingRow[];
}

export interface Scorer {
  position: number;
  player: string;
  team: string;
  goals: number;
  /** Di cui su rigore. */
  penalties: number;
  shots: number;
  /** xG di tutti i tiri, segnati o no. */
  xg: number;
}

export interface AssistMan {
  position: number;
  player: string;
  team: string;
  assists: number;
  /** Passaggi che hanno portato a un tiro. */
  key_passes: number;
  /** xG dei tiri che il giocatore ha servito. */
  xa: number;
}

/** Marcatori e assistman: fatti, come la classifica. Da Understat, autogol
 *  esclusi; l'assist e' l'ultimo passaggio prima del gol. */
export interface Players {
  season: string;
  matches: number;
  source: string;
  scorers: Scorer[];
  assists: AssistMan[];
}

export interface ExpectedPointsRow {
  team: string;
  position: number;
  played: number;
  points: number;
  points_per_game: number | null;
  /** Partite giocate con una previsione nel registro. */
  predicted_matches: number;
  /** Somma di 3·p(vittoria) + p(pareggio) su quelle partite. */
  expected_points: number | null;
  /** I punti fatti davvero nelle stesse partite. */
  points_in_predicted: number | null;
  expected_points_per_game: number | null;
  /** Punti fatti + attesi a partita × partite rimaste. Un'estrapolazione:
   *  gli avversari che restano non contano. */
  projected_points: number | null;
}

/** Punti attesi dal modello di produzione, solo sulle partite giocate. */
export interface ExpectedPoints {
  season: string;
  total_games: number;
  model_version: string;
  table: ExpectedPointsRow[];
}

export interface MarketHit {
  key: string;
  label: string;
  /** Quanti esiti ha il mercato: 3 per l'1X2, 2 per gli altri. */
  outcomes: number;
  hits: number;
  resolved: number;
  /** Quanto spesso l'esito "si'" e' capitato sulle stesse partite: il metro.
   *  "Segna la squadra di casa" esce tre volte su quattro comunque. */
  base_rate: number | null;
}

/** Quante volte il lato piu' probabile di ogni mercato e' uscito, sulle
 *  giornate chiuse: le stesse partite del conto 1X2 ufficiale. */
export interface RoundHits {
  matchday: number;
  hits: number;
  /** Partite x mercati della giornata. */
  resolved: number;
}

export interface MarketHits {
  season: string;
  matches: number;
  markets: MarketHit[];
  /** Per giornata chiusa, i pronostici indovinati su tutti i mercati. */
  by_round: RoundHits[];
}

export interface Picks {
  season: string;
  matchday: number | null;
  /** La soglia dichiarata dal progetto (config.QUOTA_MINIMA_SELEZIONE), non un
   *  parametro della richiesta: la linea principale non si ritaglia a chiamata. */
  min_odds: number;
  matches_total: number;
  most_probable: Selection[];
  most_probable_resolved: number;
  most_probable_won: number;
  with_min_odds: Selection[];
  with_min_odds_resolved: number;
  with_min_odds_won: number;
}

export interface Selections {
  season: string;
  max_odds: number;
  min_odds: number | null;
  matchday: number | null;
  excluded_markets: string[];
  count: number;
  resolved: number;
  won: number;
  /** Partite con una previsione nel perimetro richiesto. */
  matches_total: number;
  /** Di quelle, quante hanno almeno un mercato dentro la banda: una banda
   *  stretta ne lascia scoperte, e il buco va detto. */
  matches_covered: number;
  best_resolved: number;
  best_won: number;
  selections: Selection[];
  /** Una per partita: la piu' probabile dentro la banda. */
  best_per_match: Selection[];
}

export interface LastRun {
  command: string;
  started_at: string | null;
  finished_at: string | null;
  exit_code: number | null;
  ok: boolean | null;
  log: string | null;
}

export interface OddsSnapshot {
  exists: boolean;
  empty: boolean | null;
  rows: number | null;
  downloaded_at: string | null;
  age_hours: number | null;
}

export interface NextAction {
  command: string | null;
  matchday: number | null;
  reason: string | null;
}

export interface Status {
  season: string | null;
  updated_at: string | null;
  current_round: number | null;
  current_round_status: RoundStatus | null;
  last_runs: LastRun[];
  odds_snapshot: OddsSnapshot;
  next_action: NextAction;
  warnings: string[];
}

/** Attenzione: NON contiene model_version. Quello sta in SeasonSummary, ed e'
 *  da li' che va preso invece di inventarsi un campo che il contratto non ha. */
export interface Health {
  status: "ok" | "degraded";
  updated_at: string | null;
  seasons: string[];
  predictions_log_exists: boolean;
  matches_logged: number;
  rounds_closed: number;
}

/** Un mercato di una partita secondo M5, accanto al mercato da cui parte. */
export interface MLMarket {
  group: string;
  market: string;
  label: string;
  p_ml: number;
  p_market: number;
  difference: number;
  fair_odds_ml: number | null;
  /** Il piu' probabile del suo gruppo secondo M5. */
  pick: boolean;
  /** Nullo finche' la partita non e' giocata. */
  won: boolean | null;
}

export interface MLMatch {
  matchday: number;
  home_team: string;
  away_team: string;
  kickoff_utc: string | null;
  status: MatchStatus | null;
  goals_home: number | null;
  goals_away: number | null;
  lambda_home_ml: number;
  lambda_away_ml: number;
  lambda_home_market: number;
  lambda_away_market: number;
  max_divergence_1x2: number;
  markets: MLMarket[];
}

/** M5 su una giornata. Dal 27/11/2026 ha un suo track record ufficiale accanto a M1. */
export interface MLRound {
  season: string;
  matchday: number;
  model: string;
  written_at: string | null;
  /** true: dal registro, prima del fischio (serie ufficiale di M5 dal 27/11/2026).
   *  false: CSV delle giornate precedenti, solo storico. */
  certified: boolean;
  matches: MLMatch[];
}

/** Una partita del calendario, prevista o no. Niente probabilita': e' il
 *  calendario, non il track record. */
export interface Fixture {
  season: string;
  matchday: number;
  home_team: string;
  away_team: string;
  kickoff_utc: string | null;
  /** Il modello l'ha gia' prezzata (escono le quote del venerdi'). */
  predicted: boolean;
  goals_home: number | null;
  goals_away: number | null;
}

/** Il modello AI (M5) contro il classico (M1) sulle stesse partite giocate.
 *  Diagnostica: il track record resta di M1. `difference` e' AI meno
 *  classico, e l'RPS si minimizza: NEGATIVO vuol dire che l'AI ha fatto
 *  meglio. L'intervallo e' nullo con meno di due giornate. */
export interface MLTrackRecord {
  season: string;
  matches: number;
  n_rounds: number;
  rps_classic: number | null;
  rps_ai: number | null;
  difference: number | null;
  ci_low: number | null;
  ci_high: number | null;
  ai_better: number;
  classic_better: number;
  rounds: { matchday: number; matches: number; rps_classic: number; rps_ai: number }[];
  per_match: {
    matchday: number;
    home_team: string;
    away_team: string;
    goals_home: number | null;
    goals_away: number | null;
    rps_classic: number;
    rps_ai: number;
  }[];
}

// --- La pagina partita (`GET /api/match/{season}/{matchday}/{home}/{away}`) ---

export interface FormMatch {
  date: string | null;
  opponent: string;
  /** H o A, dal punto di vista della squadra. */
  venue: string;
  goals_for: number;
  goals_against: number;
  /** W, D o L. */
  outcome: string;
}

/** Medie sulla finestra. Null quando la fonte non ha il dato. */
export interface FormAverages {
  goals_for: number | null;
  goals_against: number | null;
  xg_for: number | null;
  xg_against: number | null;
  shots_for: number | null;
  shots_against: number | null;
  shots_on_target_for: number | null;
  shots_on_target_against: number | null;
  corners_for: number | null;
  corners_against: number | null;
  /** Passaggi avversari per azione difensiva: piu' basso = pressing piu' alto. */
  ppda: number | null;
}

export interface FormWindow {
  matches: FormMatch[];
  n: number;
  points: number;
  averages: FormAverages;
  data_through: string | null;
}

export interface TeamForm {
  team: string;
  overall: FormWindow;
  at_venue: FormWindow;
}

export interface Absentee {
  player: string;
  reason: string | null;
  reason_label: string | null;
  doubtful: boolean;
}

export interface Absentees {
  /** False se lo snapshot non copre la partita: NON vuol dire "nessun assente". */
  available: boolean;
  downloaded_at: string | null;
  home: Absentee[];
  away: Absentee[];
}

export interface Distribution {
  scores: { home: number; away: number; p: number }[];
  total_goals: { goals: string; p: number }[];
  rho: number;
}

/** Tiri, tiri in porta o angoli di una partita: previsione del modello o media. */
export interface TeamStat {
  /** shots | shots_on_target | corners */
  stat: string;
  home: number | null;
  away: number | null;
  /** "model": valore atteso dal modello secondario; "average": media ultime 5. */
  source: "model" | "average";
}

export interface MatchDetail {
  /** Senza abbonamento, per una partita non giocata: solo i campi pubblici. */
  match: Match;
  team_stats: TeamStat[];
  form_home: TeamForm;
  form_away: TeamForm;
  absentees: Absentees;
  prediction: Distribution | null;
  context_note: string;
}