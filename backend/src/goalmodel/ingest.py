"""
Ingestion multi-fonte per il dataset Serie A.

Scarica i dati grezzi da tutte le fonti e li salva in Parquet dentro data/raw/.
Ogni stage e' indipendente e ri-eseguibile: soccerdata mantiene una cache
locale persistente (~/soccerdata/data/), quindi rilanciare uno stage gia'
completato non ri-scarica nulla.

    goalmodel ingest --stage matches      # veloce,  ~10 secondi
    goalmodel ingest --stage understat    # veloce,  ~2 minuti
    goalmodel ingest --stage elo          # veloce,  ~1 minuto
    goalmodel ingest --stage scorers      # marcatori ESPN, incrementale
    goalmodel ingest --stage schedule     # medio,   ~5 minuti
    goalmodel ingest --stage lineups      # LENTO,   ore
    goalmodel ingest --stage missing      # LENTO,   richiede un browser
    goalmodel ingest --stage all
    goalmodel ingest --stage all --no-parallel

PARALLELISMO: FRA GLI HOST, MAI DENTRO UNO
Con `--stage all` gli stage che contattano server DIVERSI girano insieme;
quelli sullo stesso server restano in fila. Non e' una cautela generica, e'
aritmetica: soccerdata dorme `rate_limit` secondi dopo ogni richiesta, nel
thread chiamante, e quel valore vale 7 secondi per FBref e 5 per WhoScored.
Due istanze FBref in due thread dormono in parallelo e raddoppiano le
richieste al secondo viste dal server — cioe' aggirano il limite invece di
rispettarlo. `--no-parallel` torna all'esecuzione in sequenza.

Quanto si guadagna, onestamente: sui tre stage di avvio (matches, understat,
schedule) la somma diventa il massimo, ~7 minuti scendono a ~5. Sugli stage
pesanti NON si guadagna niente, perche' sono tutti su FBref e restano in fila
fra loro. Le ore stanno nel limite di frequenza, e quello non si tocca.

ATTENZIONE AI TEMPI: gli stage 'lineups' e 'player_stats' fanno una richiesta
per partita. Su 4580 partite sono 4580 x 7 secondi, cioe' quasi nove ore di
sola attesa. Lanciali di notte. La cache rende l'operazione incrementale,
quindi si puo' interrompere e riprendere.

WhoScored (stage 'missing') usa Selenium e richiede un browser installato.
Se non serve subito, si salta: il modello T-24h parte senza.
"""

import argparse
import json
import logging
import sys
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from functools import partial
from pathlib import Path

import pandas as pd
import soccerdata as sd

from . import config, storage

try:  # la barra e' un di piu': senza tqdm tutto funziona identico
    from tqdm import tqdm as _TQDM
except ImportError:  # pragma: no cover
    _TQDM = None

# ---------------------------------------------------------------------------
# Configurazione
# ---------------------------------------------------------------------------
# Leghe, stagioni e percorsi vengono da src/config.py: unica fonte di verita'.
# Per cambiare perimetro modifica quel file, non questo.

LEAGUE = config.LEAGUES
SEASONS = config.SEASONS

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s")
log = logging.getLogger("ingest")


def save(df: pd.DataFrame, name: str) -> None:
    """Salva resettando l'indice (soccerdata usa MultiIndex). Dove, lo sa `storage`."""
    storage.scrivi("raw", name, df.reset_index())
    log.info("%-22s %6d righe, %2d colonne -> %s",
             name, len(df), df.shape[1], storage.percorso("raw", name).name)


# ---------------------------------------------------------------------------
# Stage 1 - Risultati e quote (football-data.co.uk)
# ---------------------------------------------------------------------------

BOM = b"\xef\xbb\xbf"


def _togli_bom(cartella: Path) -> int:
    """
    Toglie il BOM dai CSV di football-data gia' in cache.

    PERCHE' SERVE, ED E' UN CASO SOLO MA NON UN CASO ISOLATO. soccerdata
    decide l'encoding dalla STAGIONE: da `2425` in poi legge `UTF-8-SIG`,
    prima `latin-1` (`match_history._parse_csv`). E' vero per quasi tutti i
    file, e `E0_2122.csv` e' l'eccezione: ha il BOM pur essendo del 2021/22,
    quindi viene letto in latin-1 e la prima colonna si chiama `ï»¿Div`
    invece di `Div`.

    Il danno non e' una colonna con un nome buffo. soccerdata rinomina
    `Div` in `league`: se `Div` non c'e', quelle 380 righe restano SENZA
    LEGA, e una chiave nulla sparisce da ogni merge senza un errore. E'
    successo al primo run sui Big 5: una stagione intera di Premier League.

    Togliere il BOM dal file rende la decisione sull'encoding irrilevante,
    invece di sperare che la soglia di soccerdata resti giusta. Idempotente:
    un file senza BOM non viene riscritto.
    """
    if not cartella.exists():
        return 0
    puliti = 0
    for csv in sorted(cartella.glob("*.csv")):
        dati = csv.read_bytes()
        if dati.startswith(BOM):
            csv.write_bytes(dati[len(BOM):])
            puliti += 1
    if puliti:
        log.info("BOM rimosso da %d file in %s", puliti, cartella)
    return puliti


def _scarica_con_urllib(mh: sd.MatchHistory) -> None:
    """
    Fa scaricare a soccerdata i CSV di football-data con `_scarica_csv`.

    Dal 24 novembre 2026 football-data rifiuta il client TLS di soccerdata
    (`tls_requests`): su `www.` risponde con un redirect circolare
    (`TooManyRedirects`), sul dominio nudo con 503. Lo stesso file arriva
    normalmente con `urllib`, `requests` e curl. Il sintomo era
    `close_round` che non trovava nessun risultato della giornata pur con il
    CSV gia' aggiornato sul sito, perche' il passo di rete non e' fatale e si
    proseguiva con la copia vecchia.

    Si sostituisce solo il download, sull'istanza e non sulla classe: il
    parsing resta quello di soccerdata, e la cache viene scritta nello stesso
    file di prima.
    """
    import io

    def download(url: str, filepath: Path | None = None, var=None):
        dati = _scarica_csv(url)
        if filepath is not None:
            filepath.parent.mkdir(parents=True, exist_ok=True)
            filepath.write_bytes(dati)
        return io.BytesIO(dati)

    mh._download_and_save = download  # type: ignore[method-assign]


def ingest_matches() -> pd.DataFrame:
    """
    Base del dataset: risultato finale e primo tempo, statistiche di partita
    (tiri, tiri in porta, corner, falli, cartellini), arbitro, e le quote
    1X2 di una decina di bookmaker piu' le quote di chiusura medie e massime.

    NOTA SUL LEAKAGE: le colonne HS/AS/HST/AST/HC/AC/HF/AF/HY/AY/HR/AR sono
    statistiche POST-partita. Servono per costruire medie mobili storiche,
    MAI come feature della riga stessa.

    Le quote (B365H/D/A, PSH/D/A, ...) sono legittime come feature perche'
    note prima del fischio d'inizio, ma vedi la discussione: se vuoi misurare
    se il modello aggiunge informazione al mercato, tienile fuori e usale
    solo come benchmark.
    """
    mh = sd.MatchHistory(leagues=LEAGUE, seasons=SEASONS)
    _scarica_con_urllib(mh)
    _togli_bom(mh.data_dir)
    df = mh.read_games()

    # LA LEGA NON PUO' MANCARE, e questo controllo e' qui perche' e' mancata.
    # Senza, il file esce scritto e il problema si manifesta piu' tardi come
    # righe che spariscono da ogni merge — che e' esattamente cio' che la
    # chiave di join deve impedire. `schema.py` lo intercetta comunque alla
    # lettura, ma li' il messaggio dice "valori nulli nella chiave" e non
    # quale stagione, che e' l'unica cosa che serve per rimediare.
    mancanti = df.index.get_level_values("league").isna()
    if mancanti.any():
        stagioni = sorted(set(df.index.get_level_values("season")[mancanti]))
        raise ValueError(
            f"{int(mancanti.sum())} partite senza lega, stagioni {stagioni}: "
            f"football-data ha cambiato l'intestazione del file. "
            f"Controllare la colonna 'Div' nei CSV in {mh.data_dir}")

    save(df, "matches")
    return df


# ---------------------------------------------------------------------------
# Stage 1b - Quote delle partite in arrivo (football-data.co.uk/fixtures.csv)
# ---------------------------------------------------------------------------

def season_from_date(d: pd.Timestamp) -> str:
    """
    Stagione soccerdata a quattro cifre dalla data della partita.

    Il file dei fixture non dice a quale stagione appartenga: contiene solo il
    turno imminente. Si deduce dal mese, con lo stacco a luglio — nessun
    campionato dei Big 5 gioca partite di lega in quel mese.
    Non si usa `config.CURRENT_SEASON` perche' andrebbe aggiornato a mano ogni
    agosto, ed e' esattamente il tipo di dettaglio che si dimentica.
    """
    start = d.year if d.month >= 7 else d.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


# Tetto alla risposta di rete. Il CSV piu' grosso di football-data e' una
# stagione completa dei Big 5, sotto il mezzo megabyte: venti sono tre ordini
# di grandezza di margine e restano un tetto vero.
MAX_BYTES_CSV = 20 * 1024 * 1024

# Cosa accettiamo come CSV. Una pagina di errore o un captcha arriva come
# `text/html`, e con `latin-1` — che non fallisce MAI sulla decodifica —
# entrerebbe in `read_csv` come dati validi.
CONTENT_TYPE_AMMESSI = ("text/csv", "text/plain", "application/csv",
                        "application/octet-stream", "application/vnd.ms-excel")


def _leggi_csv(src: str | Path) -> pd.DataFrame:
    """
    Legge il CSV da rete con header da browser, o da file locale.

    Gli header servono perche' alcuni server rifiutano le richieste che non
    sembrano un browser. Non e' il caso di football-data — provato: risponde
    503 anche con header completi mentre altri host rispondono 200, quindi il
    blocco e' verso l'ambiente, non verso l'User-Agent — ma costa una riga e
    toglie una variabile quando il download fallisce.

    IL CONFINE DI FIDUCIA STA QUI (audit B5). Quello che torna dalla rete e'
    ostile finche' non e' verificato, e tre cose lo verificano prima che
    `read_csv` lo veda:

      - lo **schema** dell'URL dev'essere http/https. `urlopen` apre anche
        `file://`, quindi senza questo controllo un percorso che arriva da
        configurazione leggerebbe un file locale credendo di essere in rete;
      - la **dimensione** ha un tetto: `resp.read()` senza limite mette in
        memoria qualsiasi cosa il server mandi;
      - il **content-type** dev'essere testo. `encoding="latin-1"` non
        fallisce mai sulla decodifica: una pagina HTML di errore o un captcha
        entrerebbero come dati validi, e arriverebbero fino al controllo delle
        colonne — che e' la difesa giusta, ma e' l'ultima, non la prima.
    """
    src = str(src)
    if not src.startswith(("http://", "https://")):
        return pd.read_csv(src, encoding="latin-1")

    import io
    return pd.read_csv(io.BytesIO(_scarica_csv(src)), encoding="latin-1")


def _scarica_csv(src: str) -> bytes:
    """
    I byte di un CSV da rete, dopo i controlli di `_leggi_csv`.

    Separata dalla lettura perche' serve anche a `ingest_matches`, che i byte
    li deve consegnare a soccerdata e non a `read_csv`.
    """
    if not src.startswith(("http://", "https://")):
        raise ValueError(f"URL non http/https: {src}")

    import urllib.error
    import urllib.request

    # Lo schema e' verificato sopra (http/https): il `noqa` copre sia la
    # Request sia la urlopen, che ruff segnala entrambe.
    req = urllib.request.Request(src, headers={  # noqa: S310
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "text/csv,text/plain,*/*",
        "Accept-Language": "it-IT,it;q=0.9,en;q=0.8",
        "Referer": "https://www.football-data.co.uk/matches.php",
    })
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310
            tipo = resp.headers.get_content_type()
            if tipo not in CONTENT_TYPE_AMMESSI:
                raise ConnectionError(
                    f"{src} ha risposto con content-type '{tipo}', non un CSV. "
                    f"Di solito e' una pagina di errore o un captcha servito "
                    f"al posto del file: aprilo nel browser per vedere cosa "
                    f"risponde davvero."
                )
            # Un byte in piu' del tetto: serve a distinguere "grande quanto il
            # tetto" da "troncato al tetto", che senza sarebbero lo stesso.
            dati = resp.read(MAX_BYTES_CSV + 1)
    except urllib.error.HTTPError as exc:
        raise ConnectionError(
            f"{src} ha risposto {exc.code}. Il sito e' spesso irraggiungibile "
            f"dai programmi pur funzionando dal browser: scaricalo a mano e usa "
            f"'goalmodel ingest --stage fixtures --fixtures-file <percorso>'."
        ) from exc

    if len(dati) > MAX_BYTES_CSV:
        raise ConnectionError(
            f"{src} ha mandato piu' di {MAX_BYTES_CSV // (1024 * 1024)} MB: "
            f"il CSV piu' grosso atteso e' sotto il mezzo megabyte, quindi "
            f"non e' il file che stiamo chiedendo."
        )
    return dati


def _parse_fixture_dates(df: pd.DataFrame) -> pd.Series:
    """
    Data e ora di football-data in un unico timestamp.

    Il formato e' britannico (giorno/mese) e l'anno compare sia a due sia a
    quattro cifre a seconda dell'annata: `dayfirst=True` copre entrambi. Senza
    di esso il 05/09 diventerebbe il 9 maggio, e l'errore passerebbe
    silenziosamente perche' e' comunque una data valida.
    """
    date = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
    if "Time" in df.columns:
        delta = pd.to_timedelta(df["Time"].astype("string") + ":00", errors="coerce")
        date = date + delta.fillna(pd.Timedelta(0))
    return date


def ingest_fixtures(source: str | Path | None = None) -> pd.DataFrame:
    """
    Quote di apertura delle partite del turno imminente.

    ATTENZIONE, IL FILE E' UNA FINESTRA, NON UN ARCHIVIO: contiene solo le
    partite dei prossimi giorni e viene sovrascritto. Se non lo si scarica in
    tempo, quelle quote non si recuperano piu' da qui.

    Le colonne vengono rinominate sullo schema di `matches.parquet` — league,
    home_team, away_team, date — perche' tutto il progetto si aggancia su
    quella quadrupla. Le colonne delle quote restano com'erano: sono le stesse
    identiche di football-data, ed e' cio' che garantisce che in produzione si
    usino le stesse quote dell'addestramento.
    """
    src = source or config.FIXTURES_URL
    downloaded_at = pd.Timestamp.now(tz="UTC")
    log.info("scarico %s", src)
    raw = _leggi_csv(src)
    # Un BOM in testa al file rinomina silenziosamente la prima colonna in
    # '﻿Div' e fa fallire tutto con un KeyError incomprensibile.
    raw.columns = [str(c).lstrip("﻿").lstrip("ï»¿").strip() for c in raw.columns]

    mancanti = [c for c in ("Div", "Date", "HomeTeam", "AwayTeam") if c not in raw.columns]
    if mancanti:
        raise ValueError(
            f"{src} non ha le colonne attese {mancanti}. Trovate: "
            f"{list(raw.columns)[:12]}. Il formato di football-data e' cambiato?"
        )

    log.info("fixtures.csv: %d righe, %d colonne, campionati %s",
             len(raw), raw.shape[1], sorted(raw["Div"].dropna().unique()))

    wanted = {k: v for k, v in config.FOOTBALL_DATA_DIV.items() if v in LEAGUE}
    df = raw[raw["Div"].isin(wanted)].copy()
    if df.empty:
        log.warning("nessuna partita per %s: il turno non e' ancora pubblicato "
                    "oppure i codici Div sono cambiati", LEAGUE)

    df["league"] = df["Div"].map(wanted)
    df["date"] = _parse_fixture_dates(df)
    df = df.rename(columns={"HomeTeam": "home_team", "AwayTeam": "away_team"})
    df = df.dropna(subset=["date", "home_team", "away_team"])
    df["season"] = df["date"].map(season_from_date)
    df["downloaded_at"] = downloaded_at

    # Nomi squadra sulla convenzione del progetto, PRIMA di qualsiasi verifica.
    from .normalize import apply_name_map, load_name_map
    df = apply_name_map(df, load_name_map())

    _check_fixture_teams(df)

    keep = ["league", "season", "date", "home_team", "away_team", "downloaded_at"]
    odds = [c for c in df.columns if c not in keep and c not in ("Div", "Date", "Time")]
    out = df[keep + odds].sort_values("date").reset_index(drop=True)

    storage.scrivi("raw", "fixtures_odds", out)
    log.info("fixtures_odds        %6d righe, %2d colonne", len(out), out.shape[1])
    if len(out):
        log.info("turno coperto: dal %s al %s (snapshot %s)",
                 out["date"].min().date(), out["date"].max().date(),
                 downloaded_at.strftime("%Y-%m-%d %H:%M UTC"))
        b365 = [c for c in ("B365H", "B365D", "B365A") if c in out.columns]
        if len(b365) == 3:
            pieno = out[b365].notna().all(axis=1).sum()
            log.info("quote B365 1X2 complete su %d/%d partite", pieno, len(out))
        else:
            log.warning("colonne B365 1X2 assenti dal file: %s", b365)
    return out


def _check_fixture_teams(df: pd.DataFrame) -> None:
    """
    Ogni squadra del file deve essere gia' nota a matches_master.

    Un nome non riconosciuto non e' un dettaglio cosmetico: la partita non si
    aggancerebbe alla quadrupla di join e sparirebbe senza rumore dalla
    previsione. Meglio un avviso esplicito con il nome esatto da aggiungere a
    team_name_map.json.
    """
    noti = storage.leggi_opzionale("interim", "matches_master",
                                   columns=["home_team", "away_team"])
    if noti is None:
        log.warning("matches_master assente: salto la verifica dei nomi squadra")
        return

    noti = set(noti["home_team"]) | set(noti["away_team"])
    presenti = set(df["home_team"]) | set(df["away_team"])
    sconosciute = sorted(presenti - noti)

    if sconosciute:
        log.warning("=" * 70)
        log.warning("%d squadre del file fixture NON riconosciute: %s",
                    len(sconosciute), sconosciute)
        log.warning("Le loro partite non si aggancerebbero e sparirebbero dalla")
        log.warning("previsione senza errore. Aggiungi la corrispondenza in")
        log.warning("%s e rilancia questo stage.", config.TEAM_NAME_MAP)
        log.warning("=" * 70)
    else:
        log.info("nomi squadra: tutte %d riconosciute", len(presenti))


# ---------------------------------------------------------------------------
# Stage 2 - xG per squadra/partita (Understat)
# ---------------------------------------------------------------------------

def scarta_cache_non_json(cartella: Path) -> list[Path]:
    """
    Toglie dalla cache di soccerdata i file `.json` che JSON non sono.

    Perche' serve: soccerdata scrive su disco la risposta COSI' COM'E' e solo
    dopo prova a leggerla. Quando Understat serve la sua pagina d'errore HTML
    (successo il 6 novembre 2026, con status 200), quella pagina resta nella
    cache con il nome del JSON. Per la stagione in corso si riscarica comunque;
    per una stagione conclusa soccerdata si fida della cache e non riscarica
    piu': lo stage fallirebbe a ogni lancio, per sempre, con un sito ormai
    tornato su.

    Il criterio e' strutturale: vuoto, o primo carattere non spazio `<`. Un
    JSON valido comincia con `{` o `[`, mai con `<`.
    """
    tolti = []
    for f in sorted(cartella.glob("*.json")):
        with f.open("rb") as fh:
            testa = fh.read(64).lstrip()
        if not testa or testa.startswith(b"<"):
            f.unlink()
            tolti.append(f)
    return tolti


@contextmanager
def risposta_understat(us: object) -> Iterator[None]:
    """
    Traduce una risposta Understat illeggibile in un errore di RETE.

    Un `JSONDecodeError` che esce da una lettura di soccerdata su Understat non
    puo' essere un bug nostro: il nostro codice non ha ancora toccato niente, e'
    il sito che ha mandato altro al posto del JSON (pagina d'errore, captcha,
    risposta vuota). Lasciarlo passare com'e' faceva credere a
    `rounds.passo` che fosse un errore del programma, e `predict_round` si
    fermava invece di proseguire con i dati presenti — il 6 novembre 2026, a
    due ore dal primo fischio della giornata 11.

    Stretto di proposito: cattura SOLO `JSONDecodeError`, e solo attorno alle
    chiamate a soccerdata. Un errore nel parsing nostro, dopo, resta un bug.
    """
    try:
        yield
    except json.JSONDecodeError as exc:
        cartella = Path(us.data_dir)  # type: ignore[attr-defined]
        tolti = scarta_cache_non_json(cartella)
        nomi = ", ".join(f.name for f in tolti[:5]) + (", ..." if len(tolti) > 5 else "")
        raise ConnectionError(
            f"Understat ha risposto con qualcosa che non e' JSON ({exc}): di "
            f"solito e' la sua pagina d'errore. Tolti dalla cache "
            f"{len(tolti)} file non validi [{nomi}]. Riprova piu' tardi con "
            f"'goalmodel ingest --stage understat'."
        ) from exc


def ingest_understat() -> pd.DataFrame:
    """
    xG e xGA per squadra e per partita. Questa e' la fonte piu' importante
    del progetto dopo i risultati: l'xG e' molto meno rumoroso dei gol e
    predice i risultati futuri meglio dei gol passati.

    Understat espone JSON, quindi e' veloce (nessun rate limit aggressivo).
    Una risposta che JSON non e' diventa un `ConnectionError`: vedi
    `risposta_understat`.
    """
    us = sd.Understat(leagues=LEAGUE, seasons=SEASONS)
    with risposta_understat(us):
        schedule = us.read_schedule()
    save(schedule, "understat_schedule")

    with risposta_understat(us):
        team_stats = us.read_team_match_stats()
    save(team_stats, "understat_team_match")
    return team_stats


def ingest_understat_shots(seasons: list[str] | None = None,
                           leagues: list[str] | None = None) -> pd.DataFrame:
    """
    Eventi tiro con coordinate e xG per singolo tiro.

    A cosa serve: e' l'unica fonte di **xG per giocatore** che il progetto
    abbia. Le statistiche giocatore-partita di FBref per la Serie A non hanno
    colonne attese (verificato su 60325 righe), quindi il blocco giocatori pesa
    le assenze con gol+assist — molto piu' rumoroso, e un attaccante che non ha
    ancora segnato pesa zero. Qui l'xG c'e', con il tiratore e il passatore.

    UNA STAGIONE PER VOLTA, SALVANDO OGNI VOLTA. Una richiesta per partita, su
    4940 partite: chiedere tutte e tredici le stagioni in una chiamata sola
    significa che un errore all'ultima butta via tutto il lavoro, e che una
    stagione che Understat non serve si porta via anche le altre. E' lo stesso
    difetto che `ingest_cups` aveva sulle coppe — la Conference League non
    scaricata per anni — e che `ingest_player_stats` gia' evita.

    Riprendibile: al rilancio salta le coppie (lega, stagione) gia' nel file.

    TRANNE LA STAGIONE IN CORSO, che si riscarica sempre. Saltarla perche'
    "c'e' gia'" congelava i tiri al giorno del primo download: il 27 ottobre
    2026 il file si fermava al 19 ottobre, i marcatori della dashboard alla
    giornata 7, e rilanciare lo stage non cambiava niente senza dirlo. Le sue
    righe vecchie si tolgono SOLO a download riuscito: un errore di rete deve
    lasciare i tiri che c'erano, non un buco. La stagione si deduce dalla data
    (`season_from_date`), non da `config.CURRENT_SEASON`, per la stessa ragione
    scritta li'.

    LA COPPIA, NON LA SOLA STAGIONE. Prima si saltava una stagione se c'era nel
    file per una lega qualsiasi: scaricare la sola Serie A 2021/22 e poi
    lanciare i Big 5 avrebbe lasciato le altre quattro leghe senza quella
    stagione per sempre, senza un errore. `leagues` serve proprio a scaricare
    una lega sola (il blocco giocatori e' della Serie A) senza quel rischio.
    """
    seasons = seasons or SEASONS
    leagues = leagues or LEAGUE
    precedente = storage.leggi_opzionale("raw", "understat_shots")
    pezzi = [precedente] if precedente is not None else []
    in_corso = season_from_date(pd.Timestamp.now())
    fatte = (set(zip(pezzi[0]["league"].astype(str), pezzi[0]["season"].astype(str), strict=True))
             if pezzi else set())
    fatte = {(lega, stagione) for lega, stagione in fatte if stagione != in_corso}
    if fatte:
        log.info("gia' scaricate: %s", sorted(fatte))

    for lega in leagues:
        for stagione in barra(seasons, f"stagioni {lega}"):
            if (lega, str(stagione)) in fatte:
                continue
            try:
                us = sd.Understat(leagues=[lega], seasons=[stagione])
                # Qui serve soprattutto a ripulire la cache: i match_*.json
                # sono migliaia, e uno solo con dentro HTML bloccherebbe la
                # stagione a ogni rilancio.
                with risposta_understat(us):
                    df = us.read_shot_events().reset_index()
                for c in df.columns:
                    if df[c].dtype == object:
                        df[c] = df[c].astype("string")
                df["league"] = lega
                df["season"] = str(stagione)
                # Le righe gia' presenti di questa coppia escono adesso, a
                # download riuscito: e' il caso della stagione in corso.
                pezzi = [p[~((p["league"].astype(str) == lega)
                             & (p["season"].astype(str) == str(stagione)))]
                         for p in pezzi]
                pezzi.append(df)
                storage.scrivi("raw", "understat_shots", pd.concat(pezzi, ignore_index=True))
                log.info("%s %s: %d tiri", lega, stagione, len(df))
            except Exception as exc:
                log.warning("%s %s: %s — proseguo", lega, stagione, type(exc).__name__)

    out = pd.concat(pezzi, ignore_index=True) if pezzi else pd.DataFrame()
    log.info("%-22s %6d righe", "understat_shots", len(out))
    return out


# ---------------------------------------------------------------------------
# Stage 2c - Marcatori e assist da ESPN (ripiego di Understat)
# ---------------------------------------------------------------------------
# PERCHE' ESISTE. La classifica marcatori della dashboard veniva solo dai tiri
# di Understat. Dal 31 ottobre 2026 Understat risponde "We will come back
# soon" su tutto il sito, e l'11 dicembre i marcatori erano fermi a 9 giornate
# su 14 senza che niente lo dicesse. FBref non e' un'alternativa: le sue
# statistiche giocatore della 2026/27 sono ferme a tre partite.
#
# ESPN espone, per ogni partita, gol, assist, autogol e tiri di ogni giocatore
# a referto, e negli eventi chiave i rigori. NON ha xG: per questo resta un
# ripiego e l'API sceglie Understat quando e' al passo (`api/players.py`).
#
# VERIFICATO prima di scriverlo, su 21 partite di novembre e dicembre 2026:
# `totalGoals` esclude gli autogol, e gol della squadra + autogol avversari
# coincidono col punteggio in tutte e 21. Il controllo resta nel parser.

ESPN_API = "https://site.api.espn.com/apis/site/v2/sports/soccer/{lega}/{risorsa}"
MAX_BYTES_JSON = 8 * 1024 * 1024   # un `summary` pesa ~300 KB
PAUSA_ESPN = 0.5                    # secondi fra due richieste

COLONNE_MARCATORI_ESPN = [
    "league", "season", "game_id", "date", "home_team", "away_team", "team",
    "player", "player_id", "goals", "penalties", "own_goals", "assists",
    "shots", "shots_on_target", "sub_in",
]


def _scarica_json(url: str) -> dict:
    """
    Un JSON da rete, con gli stessi controlli di `_scarica_csv`: schema
    https, content-type, tetto alla dimensione, e un dizionario come radice.
    Una pagina di manutenzione arriva con 200 e `text/html`, come Understat.
    """
    if not url.startswith("https://"):
        raise ValueError(f"URL non https: {url}")

    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers={  # noqa: S310 - schema verificato sopra
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
            tipo = resp.headers.get_content_type()
            if tipo != "application/json":
                raise ConnectionError(f"{url} ha risposto '{tipo}', non JSON")
            dati = resp.read(MAX_BYTES_JSON + 1)
    except urllib.error.HTTPError as exc:
        raise ConnectionError(f"{url} ha risposto {exc.code}") from exc
    if len(dati) > MAX_BYTES_JSON:
        raise ConnectionError(f"{url}: risposta oltre {MAX_BYTES_JSON} byte")
    try:
        out = json.loads(dati)
    except json.JSONDecodeError as exc:
        raise ConnectionError(f"{url}: JSON non valido ({exc})") from exc
    if not isinstance(out, dict):
        raise ConnectionError(f"{url}: la radice del JSON non e' un oggetto")
    return out


def marcatori_da_summary(summary: dict, league: str, season: str) -> pd.DataFrame:
    """
    Una riga per giocatore a referto, dal `summary` ESPN di una partita.

    Pura, senza rete: e' la parte che si testa. Solleva `ValueError` se il
    JSON non ha la forma attesa o se i gol non tornano col punteggio — una
    partita sbagliata in classifica marcatori non si vede, quindi si scarta.
    """
    try:
        comp = summary["header"]["competitions"][0]
        game_id = str(summary["header"]["id"])
        squadre = {c["homeAway"]: c["team"]["displayName"] for c in comp["competitors"]}
        punteggio = {c["team"]["displayName"]: int(c["score"]) for c in comp["competitors"]}
        rosters = summary["rosters"]
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ValueError(f"summary ESPN senza la forma attesa: {exc!r}") from exc
    if set(squadre) != {"home", "away"} or len(rosters) != 2:
        raise ValueError(f"partita {game_id}: attese due squadre, casa e trasferta")

    # Rigori: dagli eventi chiave. Il primo partecipante e' chi ha segnato.
    rigori: dict[str, int] = {}
    for ev in summary.get("keyEvents") or []:
        if (ev.get("type") or {}).get("text") == "Penalty - Scored" and ev.get("participants"):
            pid = str(ev["participants"][0]["athlete"]["id"])
            rigori[pid] = rigori.get(pid, 0) + 1

    righe = []
    for roster in rosters:
        squadra = roster["team"]["displayName"]
        for p in roster.get("roster") or []:
            stat = {s["name"]: s.get("value") or 0 for s in p.get("stats") or []}
            if not stat.get("appearances"):
                continue  # in panchina e mai entrato
            pid = str(p["athlete"]["id"])
            righe.append({
                "team": squadra,
                "player": p["athlete"]["displayName"],
                "player_id": pid,
                "goals": int(stat.get("totalGoals", 0)),
                "penalties": rigori.get(pid, 0),
                "own_goals": int(stat.get("ownGoals", 0)),
                "assists": int(stat.get("goalAssists", 0)),
                "shots": int(stat.get("totalShots", 0)),
                "shots_on_target": int(stat.get("shotsOnTarget", 0)),
                "sub_in": bool(stat.get("subIns", 0)),
            })
    df = pd.DataFrame(righe, columns=COLONNE_MARCATORI_ESPN[6:])

    # Il controllo che giustifica la fonte: gol + autogol avversari = punteggio.
    for squadra, avversaria in ((squadre["home"], squadre["away"]),
                                (squadre["away"], squadre["home"])):
        fatti = df.loc[df["team"] == squadra, "goals"].sum()
        autogol = df.loc[df["team"] == avversaria, "own_goals"].sum()
        if fatti + autogol != punteggio[squadra]:
            raise ValueError(
                f"partita {game_id}: {squadra} ha {punteggio[squadra]} gol ma il "
                f"referto ne conta {fatti} piu' {autogol} autogol avversari")

    df.insert(0, "away_team", squadre["away"])
    df.insert(0, "home_team", squadre["home"])
    df.insert(0, "date", pd.Timestamp(comp["date"]).tz_convert("UTC").tz_localize(None))
    df.insert(0, "game_id", game_id)
    df.insert(0, "season", season)
    df.insert(0, "league", league)
    return df[COLONNE_MARCATORI_ESPN]


def ingest_scorers(leagues: list[str] | None = None) -> pd.DataFrame:
    """
    Marcatori e assist della stagione in corso, da ESPN, partita per partita.

    INCREMENTALE. Le date vengono dal calendario FBref (`fbref_schedule`, gia'
    aggiornato da `schedule`), e una data si interroga solo se non tutte le sue
    partite sono gia' nel file: a regime sono una ventina di richieste a
    giornata. Le partite chiuse non cambiano, quindi non si riscaricano.

    Un errore su una partita la salta e lo dice, senza perdere le altre; il
    file si scrive solo se c'e' qualcosa di nuovo.
    """
    leagues = leagues or list(config.LEAGUES_PRODUZIONE)
    stagione = season_from_date(pd.Timestamp.now())
    adesso = pd.Timestamp.now(tz="UTC").tz_localize(None)

    precedente = storage.leggi_opzionale("raw", "espn_player_match")
    pezzi = [precedente] if precedente is not None else []
    fatte = set(precedente["game_id"].astype(str)) if precedente is not None else set()

    calendario = storage.leggi("raw", "fbref_schedule")
    nuove = 0
    for lega in leagues:
        codice = config.ESPN_LEAGUE.get(lega)
        if codice is None:
            log.warning("%s: nessun codice ESPN in config.ESPN_LEAGUE, salto", lega)
            continue
        cal = calendario[(calendario["league"] == lega)
                         & (calendario["season"].astype(str) == stagione)
                         & calendario["date"].notna()]
        giocate = pd.to_datetime(cal["date"])
        giocate = giocate[giocate < adesso.normalize()  + pd.Timedelta(days=1)]
        attese = giocate.dt.normalize().value_counts()

        gia = (precedente[(precedente["league"] == lega)
                          & (precedente["season"].astype(str) == stagione)]
               if precedente is not None else pd.DataFrame(columns=COLONNE_MARCATORI_ESPN))
        coperte = (pd.to_datetime(gia["date"]).dt.normalize()
                   .groupby(gia["game_id"]).first().value_counts())

        for giorno in barra(sorted(attese.index), f"date ESPN {lega}"):
            if coperte.get(giorno, 0) >= attese[giorno]:
                continue
            # La data di FBref e' quella locale, ESPN ragiona sul suo fuso: in
            # Serie A coincidono sempre (12:30-20:45 italiane), il giorno dopo
            # si chiede solo se nel primo mancano partite attese.
            trovate = 0
            for g in (giorno, giorno + pd.Timedelta(days=1)):
                if g != giorno and trovate >= attese[giorno]:
                    break
                url = ESPN_API.format(lega=codice, risorsa=f"scoreboard?dates={g:%Y%m%d}")
                try:
                    eventi = _scarica_json(url).get("events") or []
                except (ConnectionError, TimeoutError, OSError) as exc:
                    log.warning("ESPN %s: %s", g.date(), exc)
                    continue
                time.sleep(PAUSA_ESPN)
                for ev in eventi:
                    eid = str(ev.get("id"))
                    finita = ((ev.get("status") or {}).get("type") or {}).get("completed")
                    if finita and g == giorno:
                        trovate += 1
                    if not finita or eid in fatte:
                        continue
                    url = ESPN_API.format(lega=codice, risorsa=f"summary?event={eid}")
                    try:
                        df = marcatori_da_summary(_scarica_json(url), lega, stagione)
                    except (ConnectionError, TimeoutError, OSError, ValueError) as exc:
                        log.warning("ESPN partita %s saltata: %s", eid, exc)
                        continue
                    finally:
                        time.sleep(PAUSA_ESPN)
                    pezzi.append(df)
                    fatte.add(eid)
                    nuove += 1

    out = pd.concat(pezzi, ignore_index=True) if pezzi else pd.DataFrame(columns=COLONNE_MARCATORI_ESPN)
    if nuove:
        storage.scrivi("raw", "espn_player_match", out)
    log.info("%-22s %6d righe, %d partite nuove", "espn_player_match", len(out), nuove)
    return out


# ---------------------------------------------------------------------------
# Stage 3 - Calendario e statistiche avanzate (FBref)
# ---------------------------------------------------------------------------

def ingest_schedule() -> pd.DataFrame:
    """
    Calendario FBref: fornisce il match_id necessario a tutti gli stage
    successivi (formazioni, statistiche giocatore, eventi).
    """
    fb = sd.FBref(leagues=LEAGUE, seasons=SEASONS)
    df = fb.read_schedule()
    save(df, "fbref_schedule")
    return df


def registra_coppe() -> list[str]:
    """
    Aggiunge le coppe UEFA al dizionario leghe di soccerdata, a runtime.

    Sono chiavi NUOVE: non sovrascrivono nessuna lega esistente. Si fa qui e
    non in `~/soccerdata/config/league_dict.json` per la stessa ragione del
    locale WhoScored — quel file e' fuori dal progetto, non e' versionato, e
    chi clona il repository si ritroverebbe uno stage che fallisce senza
    capire perche'.
    """
    from soccerdata._config import LEAGUE_DICT

    # LEAGUE_DICT e' globale in soccerdata e con gli stage in parallelo
    # `cups` e `missing` possono mutarlo insieme.
    with _LOCK_LEGHE:
        for chiave, nome in config.FBREF_CUPS.items():
            LEAGUE_DICT.setdefault(chiave, {
                "FBref": nome, "season_start": "Aug", "season_end": "May",
            })
    return list(config.FBREF_CUPS)


def ingest_cups() -> pd.DataFrame:
    """
    Calendario di Champions, Europa e Conference League.

    Serve al blocco A: senza, la congestione da coppa infrasettimanale e'
    invisibile, perche' il calendario di campionato non cambia quando una
    squadra gioca il martedi'. E' ingestion di solo calendario — una richiesta
    per competizione e stagione, niente browser.

    SI ISOLA PER (COMPETIZIONE, STAGIONE), NON PER COMPETIZIONE. La versione
    precedente chiedeva tutte le stagioni di una coppa in una chiamata sola e
    catturava l'errore per competizione. Sembra abbastanza, e non lo e': la
    Conference League non esiste prima del 2021/22, soccerdata solleva
    `KeyError: '1415'` invece di restituire vuoto, e l'eccezione si portava via
    l'INTERA competizione — comprese le stagioni che c'erano.

    Non e' un'ipotesi: e' successo. Il file conteneva 4140 partite di sola
    Champions (1766) ed Europa (2374), zero di Conference, e il numero 4140
    era finito nella documentazione come se le coppe fossero tre. Le stagioni
    2021/22 in poi della Conference non sono mai state scaricate, e sono
    proprio quelle che si sovrappongono al test set.

    Il numero di richieste non cambia: soccerdata ne fa comunque una per
    stagione. Cambia solo dove si mette il `try`.
    """
    coppe = registra_coppe()
    # Quello che il file ha gia': serve a distinguere "questa coppa non
    # esisteva" da "questo giro non l'ha presa", e a non buttare la seconda.
    precedente = storage.leggi_opzionale("raw", "fbref_cups_schedule")
    avute_prima = (set(zip(precedente["league"], precedente["season"].astype(str),
                           strict=True))
                   if precedente is not None else set())

    pezzi = []
    prese = set()
    for coppa in barra(coppe, "coppe"):
        righe_coppa = 0
        stagioni_ok = 0
        for stagione in SEASONS:
            try:
                fb = sd.FBref(leagues=[coppa], seasons=[stagione])
                df = fb.read_schedule().reset_index()
            except Exception as exc:
                # DUE CASI CHE SEMBRANO UNO. Una stagione in cui la
                # competizione non esisteva ancora e' normale (la Conference
                # prima del 2021/22) e sta a livello debug. Una stagione che
                # il file AVEVA e ora non arriva e' un'altra cosa — un
                # CAPTCHA, un timeout — e va detta forte, perche' senza
                # questo messaggio la perdita si vede solo contando le righe.
                livello = log.warning if (coppa, stagione) in avute_prima else log.debug
                livello("%s %s non scaricata (%s)%s", coppa, stagione,
                        type(exc).__name__,
                        ": c'era gia' nel file, la tengo" if (coppa, stagione) in avute_prima else "")
                continue
            if df.empty:
                continue
            pezzi.append(df.assign(competition=coppa))
            prese.add((coppa, stagione))
            righe_coppa += len(df)
            stagioni_ok += 1
        if righe_coppa:
            log.info("%-26s %5d partite su %d stagioni",
                     coppa, righe_coppa, stagioni_ok)
        else:
            log.warning("%s: nessuna stagione disponibile", coppa)

    if not pezzi:
        raise RuntimeError("nessuna coppa scaricata")
    out = pd.concat(pezzi, ignore_index=True)

    # UN GIRO PARZIALE NON DEGRADA IL FILE. Scrivere solo cio' che si e'
    # appena scaricato significa che un CAPTCHA su una stagione la cancella
    # dallo storico, e il file resta plausibile: e' successo il 22 settembre
    # 2026, quando questo stage ha finalmente preso la Conference League (837
    # partite) e nello stesso giro ha perso la Champions 2026/27 per un
    # CAPTCHA. Le (coppa, stagione) che c'erano e non sono tornate si
    # riportano dal file vecchio.
    if precedente is not None:
        mancanti = avute_prima - prese
        if mancanti:
            chiavi = list(zip(precedente["league"], precedente["season"].astype(str),
                              strict=True))
            recuperate = precedente[[c in mancanti for c in chiavi]]
            out = pd.concat([out, recuperate], ignore_index=True)
            log.warning("riportate dal file precedente %d partite di %d "
                        "(coppa, stagione) che questo giro non ha preso: %s",
                        len(recuperate), len(mancanti), sorted(mancanti)[:5])

    storage.scrivi("raw", "fbref_cups_schedule", out)
    log.info("%-22s %6d righe, %2d colonne",
             "fbref_cups_schedule", len(out), out.shape[1])
    return out


def ingest_team_stats() -> None:
    """
    Statistiche avanzate di squadra per partita, dai dati Opta/StatsPerform
    con cui FBref e' in partnership. Molto piu' ricche dei tiri/corner base.

    stat_type disponibili: 'schedule', 'shooting', 'keeper', 'passing',
    'passing_types', 'goal_shot_creation', 'defense', 'possession', 'misc'.

    opponent_stats=True restituisce le stesse metriche dal punto di vista
    dell'avversario, utile per costruire la coppia (prodotto, subito).
    """
    fb = sd.FBref(leagues=LEAGUE, seasons=SEASONS)
    tipi = ["shooting", "possession", "passing", "defense"]
    for stat_type in barra(tipi, "team stats"):
        try:
            df = fb.read_team_match_stats(stat_type=stat_type)
            save(df, f"fbref_team_{stat_type}")
        except Exception as exc:  # copertura incompleta su stagioni vecchie
            log.warning("team stats '%s' non disponibile: %s", stat_type, exc)


# ---------------------------------------------------------------------------
# Stage 4 - Layer giocatori
# ---------------------------------------------------------------------------

def ingest_lineups() -> pd.DataFrame:
    """
    Formazioni: chi era in campo, titolare o subentrato, con i minuti.

    E' la base per il layer giocatori:
      - quota minuti stagionali degli assenti (feature B)
      - forza dell'XI schierato aggregando rating individuali (feature C)
      - indice di turnover: quanti titolari cambiati rispetto alla partita
        precedente (segnale forte nelle settimane di coppa)

    LENTO: una richiesta HTTP per partita.
    """
    fb = sd.FBref(leagues=LEAGUE, seasons=SEASONS)
    df = fb.read_lineup()
    save(df, "fbref_lineups")
    return df


def ingest_player_stats(seasons: list[str] | None = None) -> pd.DataFrame:
    """
    Statistiche per giocatore e per partita: minuti, gol, assist, xG, xA.

    E' la base del peso delle assenze. Serve il PER PARTITA e non l'aggregato
    stagionale: i minuti di fine stagione contengono quelli giocati DOPO la
    partita da predire, e usarli sarebbe leakage. Con il per partita si
    calcolano i minuti alla data, che e' l'unica cosa lecita.

    MOLTO LENTO: una richiesta per partita. Riprendibile — si salva a ogni
    stagione e al rilancio si riparte da dove si era arrivati.

    Le colonne arrivano con un MultiIndex e una colonna `age` che mescola
    interi e stringhe tipo `25-182`: si appiattisce e si converte, altrimenti
    il parquet non si scrive e si perde tutto il lavoro sull'ultima riga.
    """
    # Ordine per valore, non cronologico: uno stage da ore va potuto fermare
    # in qualsiasi momento avendo gia' in mano le stagioni che servono a
    # misurare. Vedi `config.SEASONS_PRIORITA`.
    seasons = seasons or config.SEASONS_PRIORITA
    precedente = storage.leggi_opzionale("raw", "fbref_player_match")
    pezzi = [precedente] if precedente is not None else []
    fatte = set(pezzi[0]["season"].astype(str)) if pezzi else set()
    if fatte:
        log.info("stagioni gia' scaricate: %s", sorted(fatte))

    for stagione in barra(seasons, "stagioni"):
        if str(stagione) in fatte:
            continue
        try:
            fb = sd.FBref(leagues=LEAGUE, seasons=[stagione])
            df = fb.read_player_match_stats(stat_type="summary").reset_index()
            df.columns = [
                "_".join(str(p) for p in c
                         if p and not str(p).startswith("Unnamed")).strip("_")
                if isinstance(c, tuple) else str(c)
                for c in df.columns
            ]
            df.columns = [c.lower().replace(" ", "_").replace("+", "_plus_")
                          for c in df.columns]
            for c in df.columns:
                if df[c].dtype == object:
                    df[c] = df[c].astype("string")
            pezzi.append(df)
            storage.scrivi("raw", "fbref_player_match", pd.concat(pezzi, ignore_index=True))
            log.info("%s: %d righe giocatore-partita", stagione, len(df))
        except Exception as exc:
            log.warning("%s: %s — proseguo con la prossima stagione",
                        stagione, type(exc).__name__)

    out = pd.concat(pezzi, ignore_index=True) if pezzi else pd.DataFrame()
    log.info("%-22s %6d righe", "fbref_player_match", len(out))
    return out


def applica_locale_whoscored() -> None:
    """
    Rimette a posto i nomi di regione che WhoScored serve tradotti.

    WhoScored localizza le pagine sulla geolocalizzazione di chi chiama: da un
    IP italiano la regione e' "Italia", non "Italy", e la mappa di soccerdata
    non aggancia piu' niente. L'errore che ne esce — `None of [Index(['ITA-Serie
    A'])] are in the [index]` — sembra una lega non supportata, e manda a
    cercare nel posto sbagliato.

    Si tocca SOLO il campo WhoScored: il file di configurazione globale
    (`~/soccerdata/config/league_dict.json`) rimpiazzerebbe l'intera voce,
    perche' soccerdata fa `dict.update` al primo livello, e porterebbe via
    anche le mappe di FBref, Understat e MatchHistory.
    """
    from soccerdata._config import LEAGUE_DICT

    from . import whoscored_patch

    with _LOCK_LEGHE:
        for chiave, nome in config.WHOSCORED_LEAGUE_OVERRIDE.items():
            if chiave in LEAGUE_DICT:
                LEAGUE_DICT[chiave]["WhoScored"] = nome
                log.info("WhoScored: '%s' -> '%s'", chiave, nome)
        whoscored_patch.applica()


def ingest_missing(seasons: list[str] | None = None) -> pd.DataFrame:
    """
    Infortunati e squalificati per singola partita, da WhoScored.

    E' il pezzo chiave del blocco B: sono informazioni note PRIMA della
    formazione ufficiale, quindi dentro l'orizzonte T-24h. E' anche l'unico
    posto dove il mercato puo' essere strutturalmente lento — il calendario si
    sa da mesi, un infortunio di giovedi' no.

    RICHIEDE UN BROWSER (Selenium + Chrome) ED E' LENTO: ~11 secondi per
    partita, misurati. Sei stagioni sono circa sette ore.

    UNA STAGIONE PER VOLTA, CON PAUSA. Chiedere tutte le stagioni in una sola
    sessione fa scattare il captcha di WhoScored, e in headless il risolutore
    non puo' nemmeno comparire: l'errore che ne esce e' un `IndexError` dentro
    soccerdata, che non somiglia per niente a "sei stato bloccato". Con
    un'istanza per stagione e una pausa in mezzo il problema non si presenta.

    SALVA A OGNI STAGIONE. Sette ore di scraping non si rifanno per un errore
    all'ultima riga, e il file gia' scritto viene riletto e completato: si puo'
    interrompere e riprendere quando si vuole.
    """
    import time

    applica_locale_whoscored()
    seasons = seasons or config.SEASONS_PRIORITA   # vedi player_stats
    pezzi = [d for d in [storage.leggi_opzionale("raw", "whoscored_missing")] if d is not None]
    viste = [d for d in [storage.leggi_opzionale("raw", "whoscored_missing_viste")]
             if d is not None]
    fatte = set(viste[0]["game_id"].astype(int)) if viste else set()
    if fatte:
        log.info("gia' scaricate %d partite: le salto", len(fatte))

    for stagione in barra(seasons, "stagioni"):
        try:
            ws = sd.WhoScored(leagues=LEAGUE, seasons=[stagione], headless=True)
            sched = ws.read_schedule().reset_index()
        except Exception as exc:
            log.warning("%s: calendario non disponibile (%s), stagione saltata",
                        stagione, type(exc).__name__)
            continue

        # IL CALENDARIO SI SALVA SEMPRE, ANCHE QUANDO NON C'E' NIENTE DA
        # SCARICARE. `features/players.py` ne ha bisogno per tradurre il
        # `game_id` di WhoScored nella quadrupla del progetto: il nome della
        # partita non basta, perche' contiene trattini anche dentro i nomi
        # squadra ("Inter Milan-AC Milan") e il parsing si romperebbe senza
        # dare errore.
        #
        # Prima questo frame restava in memoria e veniva buttato: lo stage
        # produceva gli assenti e non il modo di agganciarli, quindi
        # `carica_assenze` falliva su una cartella che nessuno scriveva. Il
        # blocco giocatori era costruibile solo se quei file erano avanzati da
        # una versione precedente del codice — e `data/` non e' versionata.
        storage.scrivi("raw", f"whoscored/schedule_{stagione}", sched)

        ids = [i for i in sched["game_id"].dropna().astype(int) if i not in fatte]
        if not ids:
            continue
        t0 = time.time()
        try:
            miss = ws.read_missing_players(match_id=ids).reset_index()
            pezzi.append(miss)
            storage.scrivi("raw", "whoscored_missing", pd.concat(pezzi, ignore_index=True))
            # Le partite senza assenti non producono righe: senza registrare
            # QUALI sono state interrogate non si distingue "nessun assente"
            # da "non scaricata", e ogni statistica a valle sarebbe calcolata
            # sulle sole partite con assenze.
            viste.append(pd.DataFrame({"season": stagione, "game_id": ids}))
            storage.scrivi("raw", "whoscored_missing_viste",
                           pd.concat(viste, ignore_index=True))
            log.info("%s: %d partite -> %d assenti (%.0f min)",
                     stagione, len(ids), len(miss), (time.time() - t0) / 60)
        except Exception as exc:
            log.warning("%s: %s — proseguo con la prossima stagione",
                        stagione, type(exc).__name__)
        time.sleep(20)

    out = pd.concat(pezzi, ignore_index=True) if pezzi else pd.DataFrame()
    log.info("%-22s %6d righe", "whoscored_missing", len(out))
    return out


# Le colonne dello snapshot degli assenti del turno: quelle che la scheda
# partita legge (`backend/api/match_detail.py`). Fissate qui perche' un frame
# vuoto — turno senza assenti — deve avere comunque la stessa forma.
#
# `has_preview` e' di WhoScored, salvato per una domanda ancora aperta: il
# 27/11/2026 le partite di sabato avevano assenti e quasi tutte quelle di
# domenica e lunedi' zero, il che somiglia piu' a "anteprima non ancora
# pubblicata" che a "rose al completo". Se `has_preview` distingue i due casi,
# la scheda potra' dirlo; finche' non e' verificato, la pagina scrive "nessun
# assente segnalato finora" e non "nessun assente".
COLONNE_ASSENTI_TURNO = ["league", "season", "home_team", "away_team", "date",
                         "game_id", "has_preview", "team", "player", "reason",
                         "downloaded_at"]


def ingest_missing_turno(giorni: int = 8, ore: float | None = None) -> pd.DataFrame:
    """
    Gli assenti delle partite dei prossimi `giorni` giorni (o `ore` ore), per la
    scheda partita e per `giorno_partita`.

    AGGIORNATO PARTITA PER PARTITA (2 dicembre 2026). Le partite interrogate
    sostituiscono le loro righe; quelle non interrogate restano con il loro
    `downloaded_at`, e quelle gia' giocate escono. Prima il file si riscriveva
    per intero: `giorno_partita`, che deve chiedere SOLO le partite delle
    prossime ore, avrebbe cancellato le liste di tutte le altre. Chiedere
    l'intera settimana ogni due ore, invece, e' cio' che il 28-30 novembre ha
    fatto scattare WhoScored: passate appese per ore, partite perse.

    UNO SNAPSHOT, NON UN ARCHIVIO, e per questo un dato separato da
    `whoscored_missing`. La lista di una partita futura cambia fino al fischio:
    `ingest_missing` segna ogni partita interrogata come vista e non la
    riscarica piu', quindi scriverci il turno in arrivo congelerebbe la lista
    del venerdi' nello storico del blocco B, che e' fatto delle liste finali.
    Ogni riga porta il `downloaded_at` della SUA interrogazione: la freschezza
    si giudica partita per partita, non sul file.

    SOLO LA LEGA DI PRODUZIONE e `no_cache`: senza, soccerdata riprende le
    pagine dalla cache e la lista resta quella della prima volta; con tutti i
    Big 5 il solo calendario costava dieci minuti (misurato il 27/11/2026).

    E' CONTESTO, NON UNA FEATURE: M1 non lo usa.

    OGNI PARTITA INTERROGATA HA ALMENO UNA RIGA, con `player` nullo se
    WhoScored non elenca assenti. Senza, "nessun assente" e "partita non
    scaricata" sarebbero la stessa assenza di righe, e la scheda direbbe
    "rosa al completo" per una partita che nessuno ha guardato.
    """
    from .normalize import apply_name_map, load_name_map

    applica_locale_whoscored()
    adesso = pd.Timestamp.now(tz="UTC")
    stagione = season_from_date(adesso)
    leghe = config.LEAGUES_PRODUZIONE

    ws = sd.WhoScored(leagues=leghe, seasons=[stagione], headless=True, no_cache=True)
    sched = ws.read_schedule().reset_index()
    sched["date"] = pd.to_datetime(sched["date"], utc=True, errors="coerce")
    finestra = pd.Timedelta(hours=ore) if ore is not None else pd.Timedelta(days=giorni)
    turno = sched[(sched["date"] > adesso) & (sched["date"] <= adesso + finestra)].copy()
    if turno.empty:
        log.info("nessuna partita nei prossimi %s: snapshot assenti invariato", finestra)
        return pd.DataFrame(columns=COLONNE_ASSENTI_TURNO)

    ids = turno["game_id"].dropna().astype(int).tolist()
    miss = ws.read_missing_players(match_id=ids).reset_index()

    mappa = load_name_map()
    turno = apply_name_map(turno, mappa)
    if "has_preview" not in turno:
        turno["has_preview"] = pd.NA
    partite = turno[["league", "season", "home_team", "away_team", "date", "game_id",
                     "has_preview"]].copy()
    partite["game_id"] = partite["game_id"].astype(int)
    if miss.empty:
        miss = pd.DataFrame(columns=["game_id", "team", "player", "reason"])
    miss["team"] = miss["team"].replace(mappa)
    miss["game_id"] = miss["game_id"].astype(int)

    out = partite.merge(miss[["game_id", "team", "player", "reason"]],
                        on="game_id", how="left")
    out["season"] = out["season"].astype(str)
    out["downloaded_at"] = adesso
    out = out[COLONNE_ASSENTI_TURNO]

    # Una squadra dell'assente che non e' nessuna delle due della partita e'
    # un nome non mappato: la riga finirebbe sotto una squadra che nessuno
    # cerca, e l'assente sparirebbe dalla scheda in silenzio.
    con_assente = out.dropna(subset=["player"])
    estranee = con_assente[(con_assente["team"] != con_assente["home_team"])
                           & (con_assente["team"] != con_assente["away_team"])]
    if not estranee.empty:
        log.warning("assenti con squadra non riconosciuta, aggiungi a %s: %s",
                    config.TEAM_NAME_MAP.name, sorted(estranee["team"].unique()))

    # Le partite NON interrogate restano com'erano, se non sono gia' giocate.
    prima = storage.leggi_opzionale("raw", "whoscored_missing_turno")
    if prima is not None and not prima.empty:
        prima = prima.reindex(columns=COLONNE_ASSENTI_TURNO)
        resta = (~prima["game_id"].astype(int).isin(partite["game_id"])
                 & (pd.to_datetime(prima["date"], utc=True) > adesso))
        out = pd.concat([prima[resta], out], ignore_index=True)

    storage.scrivi("raw", "whoscored_missing_turno", out)
    log.info("assenti del turno: %d partite interrogate, %d assenti; snapshot con %d partite",
             len(partite), len(con_assente), out["game_id"].nunique())
    return out


# ---------------------------------------------------------------------------
# Stage 5 - Rating Elo (ClubElo)
# ---------------------------------------------------------------------------

def ingest_elo() -> pd.DataFrame:
    """
    Storico Elo giornaliero per ogni squadra apparsa in Serie A nel periodo.

    Perche' scaricarlo invece di calcolarlo? Perche' l'Elo di ClubElo tiene
    conto anche delle coppe europee: cattura il fatto che il Napoli affronta
    avversari di livello diverso rispetto a chi gioca solo il campionato.
    Poi calcolerai comunque anche un Elo tuo, tarato sulla sola Serie A, e
    userai entrambi.

    read_team_history() restituisce la serie storica completa per squadra:
    una richiesta per squadra invece di una per data. Molto piu' efficiente.
    """
    sched = storage.leggi_opzionale("raw", "fbref_schedule")
    if sched is None:
        raise FileNotFoundError("fbref_schedule mancante: lancia prima --stage schedule")
    teams = sorted(set(sched["home_team"]) | set(sched["away_team"]))
    log.info("Squadre trovate: %d", len(teams))

    elo = sd.ClubElo()
    frames = []
    consecutive_failures = 0

    for team in barra(teams, "squadre"):
        try:
            hist = elo.read_team_history(team).reset_index()
            hist["team"] = team
            frames.append(hist)
            consecutive_failures = 0
        except Exception as exc:
            # I nomi squadra tra ClubElo e FBref non sempre coincidono: un
            # fallimento isolato e' normale e si mappa a mano. Fallimenti
            # consecutivi su squadre note significano invece che il servizio
            # e' giu' (tipicamente 502), e insistere e' inutile.
            consecutive_failures += 1
            log.warning("Elo non trovato per '%s': %s", team, exc)
            if consecutive_failures >= 3:
                log.error(
                    "3 fallimenti consecutivi su ClubElo: il servizio sembra "
                    "non disponibile. Lo stage 'elo' e' opzionale, riprova piu' "
                    "tardi e prosegui con gli altri."
                )
                break

    if not frames:
        log.error("nessun dato Elo scaricato: stage saltato")
        return pd.DataFrame()

    df = pd.concat(frames, ignore_index=True)
    save(df, "clubelo_history")
    return df


# ---------------------------------------------------------------------------
# Esecuzione degli stage: cosa si puo' parallelizzare, e cosa no
# ---------------------------------------------------------------------------
#
# IL COLLO DI BOTTIGLIA NON E' QUESTA MACCHINA. Misurato su soccerdata 1.9.1:
# dopo OGNI richiesta la libreria esegue `time.sleep(self.rate_limit)` nel
# thread chiamante, e il valore dipende dalla fonte:
#
#     FBref          7 s     una richiesta per partita negli stage pesanti
#     WhoScored      5 s     piu' il caricamento della pagina in Selenium
#     Understat      0 s
#     ClubElo        0 s
#     football-data  0 s
#
# Quindi `player_stats` su 4580 partite costa 4580 x 7 s ~= 8.9 ORE, e sono
# quasi tutte `sleep`. Con venti core e quindici giga liberi, CPU e RAM non
# c'entrano niente.
#
# PERCHE' NON SI PARALLELIZZA DENTRO UN HOST. Quel `sleep` e' PER ISTANZA e
# PER THREAD: due istanze FBref in due thread dormono in parallelo e
# raddoppiano la frequenza delle richieste viste dal server. Non e' un
# aumento di velocita', e' aggirare il limite — e FBref blocca per molto meno.
# Lo stesso vale per WhoScored, dove per giunta ogni worker vuole un browser
# suo (~400 MB) e la pagina serve un captcha quando si insiste (e' gia'
# scritto in `ingest_missing`: una stagione per volta, con pausa).
#
# COSA SI PARALLELIZZA DAVVERO: gli host fra loro. football-data, Understat,
# FBref, ClubElo e WhoScored sono server diversi; farli lavorare insieme non
# aumenta il carico di nessuno di loro. Ogni host resta servito da un flusso
# di richieste seriale, esattamente come prima.
#
# QUANTO SI GUADAGNA, ONESTAMENTE. Sui tre stage di avvio (matches, understat,
# schedule) si passa dalla somma al massimo: ~7 minuti diventano ~5. Sugli
# stage pesanti non si guadagna NIENTE, perche' sono tutti su FBref e restano
# in fila fra loro. Chi cerca le ore deve guardare la cache, non i thread.

# Stage -> host contattato. Due stage sullo stesso host non girano mai insieme.
HOST_DI_STAGE: dict[str, str] = {
    "matches": "football-data",
    "fixtures": "football-data",
    "understat": "understat",
    "shots": "understat",
    "scorers": "espn",
    "schedule": "fbref",
    "cups": "fbref",
    "team_stats": "fbref",
    "lineups": "fbref",
    "player_stats": "fbref",
    "missing": "whoscored",
    "missing_turno": "whoscored",
    "elo": "clubelo",
}

# Richieste concorrenti ammesse per host. Sono tutte a 1 di proposito: il
# parallelismo sta FRA gli host, non dentro. La mappa esiste comunque esplicita
# perche' e' il posto dove si discute un eventuale cambiamento, e perche' un
# numero scritto si nota, mentre un limite implicito no.
LIMITE_PER_HOST: dict[str, int] = {
    "football-data": 1,
    "understat": 1,
    "fbref": 1,
    "whoscored": 1,
    "clubelo": 1,
    "espn": 1,
}

# `registra_coppe` e `applica_locale_whoscored` mutano LEAGUE_DICT, che e'
# globale in soccerdata. Con gli stage in parallelo possono capitare insieme.
_LOCK_LEGHE = threading.Lock()


def barra(iterabile, descrizione: str, totale: int | None = None):
    """
    Barra di avanzamento, se tqdm c'e' e siamo su un terminale.

    Non e' una dipendenza dura: senza tqdm, o in un log su file, o in CI,
    l'iterabile torna quello che era. Una barra scritta in un file di log
    produce migliaia di righe di controllo e rende il log illeggibile.
    """
    if not _TQDM or not sys.stderr.isatty():
        return iterabile
    return _TQDM(iterabile, desc=descrizione, total=totale,
                 unit="", leave=False, dynamic_ncols=True)


def _esegui_uno(nome: str, fixtures_file: str | None,
                semafori: dict[str, threading.Semaphore]) -> tuple[str, Exception | None]:
    """Uno stage, tenendo occupato il suo host per tutta la durata."""
    sem = semafori[HOST_DI_STAGE.get(nome, nome)]
    with sem:
        log.info("=== stage: %s (host %s) ===", nome, HOST_DI_STAGE.get(nome, "?"))
        inizio = time.monotonic()
        try:
            if nome == "fixtures":
                ingest_fixtures(fixtures_file)
            else:
                STAGES[nome]()
            log.info("=== stage '%s' fatto in %.1f min ===",
                     nome, (time.monotonic() - inizio) / 60)
            return nome, None
        except Exception as exc:
            log.error("stage '%s' fallito dopo %.1f min: %s",
                      nome, (time.monotonic() - inizio) / 60, exc)
            return nome, exc


def esegui(stages: list[str], parallelo: bool = True,
           fixtures_file: str | None = None) -> dict[str, Exception | None]:
    """
    Esegue gli stage richiesti, restituendo l'esito di ciascuno.

    In sequenza (`parallelo=False`) l'ordine e' quello ricevuto, che e' quello
    di `ORDER`: prima i veloci, cosi' si ha subito qualcosa con cui lavorare.

    In parallelo si usano THREAD e non processi: questi stage passano il tempo
    ad aspettare la rete e a dormire dentro `time.sleep`, e in entrambi i casi
    il GIL e' rilasciato. Dei processi costerebbero memoria e serializzazione
    dei DataFrame senza guadagnare niente.

    IL NUMERO DI WORKER E' len(stages), NON il numero di host. Sembra
    sprecato — tanto i semafori ne lasciano passare uno per host — ed e'
    invece l'unica scelta corretta: un worker BLOCCATO su un semaforo occupa
    comunque il suo posto nel pool. Con tre stage su due host e due soli
    worker, il secondo stage di FBref si prende un worker e ci resta fermo,
    e lo stage di WhoScored — il cui host e' libero — aspetta in coda che
    si liberi un posto.

    Non e' teorico: con `--stage cups player_stats missing` avrebbe fatto
    partire le quindici ore di WhoScored DOPO le nove di FBref invece che
    insieme, cioe' ventiquattro ore invece di quindici. I thread fermi su un
    semaforo non costano niente; un host lasciato inattivo costa ore.
    """
    if not stages:
        raise ValueError("nessuno stage da eseguire: la lista e' vuota")

    semafori = {h: threading.Semaphore(n) for h, n in LIMITE_PER_HOST.items()}
    for nome in stages:  # uno stage su un host ignoto resta comunque serializzato
        semafori.setdefault(HOST_DI_STAGE.get(nome, nome), threading.Semaphore(1))

    if not parallelo or len(stages) == 1:
        esiti = {}
        for nome in barra(stages, "stage"):
            _, exc = _esegui_uno(nome, fixtures_file, semafori)
            esiti[nome] = exc
        return esiti

    host = {HOST_DI_STAGE.get(n, n) for n in stages}
    log.info("parallelo: %d stage su %d host distinti (%s)",
             len(stages), len(host), ", ".join(sorted(host)))

    esiti: dict[str, Exception | None] = {}
    with ThreadPoolExecutor(max_workers=len(stages), thread_name_prefix="stage") as pool:
        futuri = [pool.submit(_esegui_uno, n, fixtures_file, semafori) for n in stages]
        for fut in barra(as_completed(futuri), "stage", totale=len(futuri)):
            nome, exc = fut.result()
            esiti[nome] = exc
    return esiti


# ---------------------------------------------------------------------------

STAGES = {
    "matches": ingest_matches,
    "fixtures": ingest_fixtures,
    "understat": ingest_understat,
    "shots": ingest_understat_shots,
    "scorers": ingest_scorers,
    "schedule": ingest_schedule,
    "cups": ingest_cups,
    "team_stats": ingest_team_stats,
    "lineups": ingest_lineups,
    "player_stats": ingest_player_stats,
    "missing": ingest_missing,
    "missing_turno": ingest_missing_turno,
    "elo": ingest_elo,
}

# Ordine consigliato: prima i veloci, cosi' hai subito qualcosa con cui
# lavorare mentre i lenti girano in background.
# L'ordine consigliato: prima i veloci, cosi' si ha subito qualcosa con cui
# lavorare. Serve anche a riordinare cio' che l'utente chiede, quindi
# `--stage schedule matches` non inverte la priorita' solo per come e' scritto.
#
# DEVE CONTENERE TUTTI GLI STAGE. `shots` non c'era, e l'effetto non era un
# ordine strano: era che `goalmodel ingest --stage shots` **non partiva**.
# argparse lo accettava (e' in STAGES), poi il filtro su ORDER lo buttava via,
# e `esegui([])` moriva con "max_workers must be greater than 0" — un messaggio
# che non nomina lo stage, non nomina ORDER e manda a cercare nel posto
# sbagliato. Il controllo qui sotto rende impossibile ripetere la dimenticanza.
ORDER = ["matches", "understat", "shots", "fixtures", "schedule", "scorers", "cups",
         "elo", "team_stats", "lineups", "player_stats", "missing", "missing_turno"]

if set(ORDER) != set(STAGES):
    raise ValueError(
        f"ORDER e STAGES non coincidono: solo in STAGES {sorted(set(STAGES) - set(ORDER))}, "
        f"solo in ORDER {sorted(set(ORDER) - set(STAGES))}. "
        f"Uno stage assente da ORDER e' invocabile ma non eseguibile."
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--stage",
        nargs="+",
        choices=list(STAGES) + ["all"],
        default=["matches"],
        metavar="STAGE",
        help="Uno o piu' stage, oppure 'all'. Con piu' stage su host diversi "
             "il parallelismo ha qualcosa da fare: "
             "`--stage matches understat schedule` contatta tre server "
             "distinti e costa quanto il piu' lento invece della somma.",
    )
    parser.add_argument(
        "--fixtures-file",
        help="solo per --stage fixtures: legge da un file locale invece che "
             "dalla rete. Utile quando il sito e' giu' o per riprodurre uno "
             "snapshot gia' scaricato.",
    )
    parser.add_argument(
        "--finestra-ore", type=float, dest="finestra_ore",
        help="solo per --stage missing_turno: interroga le partite delle "
             "prossime N ore invece della settimana. Lo usa `giorno-partita`, "
             "che gira ogni due ore e non deve martellare WhoScored.",
    )
    parser.add_argument(
        "--parallel", dest="parallelo", action=argparse.BooleanOptionalAction,
        default=True,
        help="esegue insieme gli stage che contattano host DIVERSI "
             "(--no-parallel per la vecchia esecuzione in sequenza). Dentro "
             "un host resta sempre seriale: il limite di frequenza di FBref e "
             "WhoScored e' li' per essere rispettato, non aggirato.")
    args = parser.parse_args()

    if "all" in args.stage:
        stages = ORDER
    else:
        # Si toglie il doppione mantenendo l'ordine di ORDER, che mette i
        # veloci per primi: cosi' `--stage schedule matches` non inverte la
        # priorita' solo perche' e' stato scritto in quell'ordine.
        chiesti = set(args.stage)
        stages = [s for s in ORDER if s in chiesti]

    if args.finestra_ore is not None:
        # Solo in questo processo, che esegue gli stage chiesti e termina.
        STAGES["missing_turno"] = partial(ingest_missing_turno, ore=args.finestra_ore)

    esiti = esegui(stages, parallelo=args.parallelo,
                   fixtures_file=args.fixtures_file)

    falliti = {n: e for n, e in esiti.items() if e is not None}
    if falliti:
        log.error("stage falliti: %s", ", ".join(sorted(falliti)))
        # Con UN solo stage richiesto l'errore e' IL risultato e va propagato.
        # Con piu' stage no: una fonte giu' butterebbe via il lavoro gia'
        # fatto dalle altre, che e' il modo peggiore di fallire.
        if len(stages) == 1:
            raise next(iter(falliti.values()))


if __name__ == "__main__":
    main()
