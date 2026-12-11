"""
Configurazione centrale. Ogni modulo importa da qui: nessun path hardcoded
sparso per il codice.
"""

import contextlib
import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Percorsi
# ---------------------------------------------------------------------------

# src/goalmodel/config.py -> src/goalmodel -> src -> radice del repository.
# Con il layout src/ il pacchetto sta due livelli sotto la radice: se un
# giorno il pacchetto si sposta, QUESTA riga e' l'unica da cambiare.
#
# VALE SOLO SE SI GIRA DAL REPOSITORY, e per due anni e' stato sempre vero.
# In un pacchetto INSTALLATO non lo e': `goalmodel` finisce in
# `site-packages/goalmodel/`, quindi `parents[2]` diventa la cartella di
# Python e `DATA` punta a `/opt/venv/lib/python3.14/data`, che non esiste.
#
# Il sintomo non assomiglia alla causa. Nel container di produzione i file
# erano montati in `/srv/data`, il mount era corretto, e l'API rispondeva
# "matches_master.parquet is missing: run 'goalmodel normalize --build'" —
# cioe' accusava un dato mancante mentre il dato c'era e il percorso era
# sbagliato.
#
# `AI_NAPLES_ROOT` rimedia, e non cambia niente per chi lavora dal repository:
# se la variabile non c'e', il calcolo resta quello di prima.
# SU VERCEL il pacchetto e' installato fra le librerie, come nell'immagine
# Docker, ma li' nessuno imposta `AI_NAPLES_ROOT`: la cartella di lavoro di una
# funzione Vercel e' la radice del progetto caricato (documentato), ed e'
# quella che si usa. La variabile `VERCEL` la imposta la piattaforma; fuori da
# Vercel questo ramo non esiste.
ROOT = Path(
    os.environ.get("AI_NAPLES_ROOT")
    # backend/src/goalmodel/config.py: la radice e' tre cartelle sopra (dal
    # 6 novembre 2026, quando src/ e' entrata in backend/; prima erano due).
    or (Path.cwd() if os.environ.get("VERCEL") else Path(__file__).resolve().parents[3])
)

def da_env(chiave: str, predefinito: str | None = None) -> str | None:
    """
    Una variabile dall'ambiente e, in mancanza, dal `.env` della radice.

    PERCHE' IN UN POSTO SOLO. L'URL del database si leggeva gia' cosi', la
    modalita' di storage no: con `GOALMODEL_STORAGE=doppio` nel `.env`, lo
    scheduler e il worker scrivevano anche in Postgres e un `goalmodel
    predict-round` lanciato a mano solo sul CSV. Il danno non si ripara dopo:
    l'import nel registro si chiude alla prima riga `live`, quindi le righe
    scritte solo su file non entrerebbero piu' nel database.

    L'ambiente vince sempre: e' cosi' che i test (`conftest.py`) e una run
    esplicita forzano un'altra modalita'.
    """
    valore = os.environ.get(chiave)
    env = ROOT / ".env"
    if not valore and env.exists():
        with env.open(encoding="utf-8") as fh:
            for riga in fh:
                k, sep, resto = riga.strip().partition("=")
                if sep and k.strip() == chiave:
                    valore = resto.strip().strip('"').strip("'")
    return valore or predefinito


DATA = ROOT / "data"
RAW = DATA / "raw"
INTERIM = DATA / "interim"
PROCESSED = DATA / "processed"
MANUAL = ROOT / "backend" / "manual"

# Il registro delle previsioni sta FUORI da data/, che e' in .gitignore.
# E' l'unico dato irriproducibile del progetto: i parquet si riscaricano, le
# previsioni no, perche' vanno scritte prima del calcio d'inizio e quel
# momento non torna. Qui dentro e' versionato, quindi ha una storia completa
# e una copia in ogni clone del repository.
TRACK_RECORD = ROOT / "track_record"

TEAM_NAME_MAP = MANUAL / "team_name_map.json"
TEAM_NAME_MAP_SUGGESTED = MANUAL / "team_name_map_suggested.json"
COACH_CHANGES = MANUAL / "coach_changes.csv"
DERBIES = MANUAL / "derbies.csv"

# Le cartelle si creano all'import, ed e' una comodita': dopo un clone i
# comandi funzionano senza `mkdir` preliminari.
#
# NON PUO' ESSERE FATALE, e lo e' stata. In un container che gira come utente
# non privilegiato con la radice montata in sola lettura, `mkdir` solleva
# `PermissionError` — e siccome succede all'IMPORT di `config`, si porta via
# tutto cio' che importa `goalmodel`, compresa un'API che quelle cartelle le
# vuole solo leggere. Il processo non partiva affatto: `PermissionError:
# '/srv/manual'` mentre l'unica cosa che serviva era leggere un file dentro.
#
# Chi ha bisogno di scrivere davvero in una di queste cartelle fallira' al
# momento della scrittura, dove l'errore nomina l'operazione vera invece di
# fermare l'avvio.
for _d in (RAW, INTERIM, PROCESSED, MANUAL, TRACK_RECORD):
    # Sola lettura o permessi mancanti: chi legge sta bene, chi scrive lo
    # scoprira' scrivendo.
    with contextlib.suppress(OSError):
        _d.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Perimetro dati
# ---------------------------------------------------------------------------

# Big 5 europei: stesso set di feature completo su tutti, ~1.800 partite/stagione.
# Per lavorare solo sull'Italia in fase di sviluppo, riduci a ['ITA-Serie A']:
# tutto il resto del codice funziona identico.
LEAGUES = [
    "ITA-Serie A",
    "ENG-Premier League",
    "ESP-La Liga",
    "GER-Bundesliga",
    "FRA-Ligue 1",
]

# 2014/15 e' il limite inferiore di Understat, che e' la fonte di xG e PPDA.
# Formato soccerdata: '1415' = stagione 2014/15.
SEASONS = [
    "1415", "1516", "1617", "1718", "1819", "1920",
    "2021", "2122", "2223", "2324", "2425", "2526",
    "2627",
]

# La stagione in corso. soccerdata la riscarica automaticamente a ogni run
# (bypassa la cache), quindi non va toccata a mano dopo ogni giornata.
CURRENT_SEASON = "2627"

# QUELLO CHE SI SERVE, che non e' quello che si ha. `LEAGUES` e' il perimetro
# dei DATI: ingestion, dataset, addestramento e misure girano su tutti e cinque
# i campionati, ed e' il motivo per cui il modello e' addestrato sui Big 5.
#
# La PRODUZIONE e' un'altra cosa. `predict_round` e `close_round` lavorano su
# una giornata per volta, e "la giornata" esiste dentro un campionato: con
# cinque leghe la giornata 1 sono 48 partite in quattro paesi, che non hanno
# ne' la stessa data ne' lo stesso stato. Il track record, poi, e' Serie A e
# solo Serie A: mescolarlo renderebbe incomparabile l'unica serie storica che
# abbiamo.
#
# Allargare la produzione significa una giornata per lega, un registro per
# lega e un archivio per lega — e va fatto di proposito, non ereditato
# dall'aver scaricato altri dati.
LEAGUES_PRODUZIONE = ["ITA-Serie A"]

SQUADRA_TARGET = "Napoli"

# ---------------------------------------------------------------------------
# La chiave di join — regola non negoziabile n.5
# ---------------------------------------------------------------------------

# NON E' LA DATA, ed e' una decisione bloccata. In un campionato all'italiana
# la quadrupla e' univoca, e questo evita del tutto i fusi orari e le partite
# rinviate: Udinese-Roma 2023/24 e' iniziata il 14 aprile e finita il 25, e le
# due fonti registrano date diverse. La data resta come controllo di coerenza.
#
# STA QUI E NON IN DIECI MODULI. Era ricopiata in quattordici posti, compresi
# i test. Aggiungere una dimensione — i Big 5 sono nel piano — voleva dire
# modificarli tutti e sperare di non dimenticarne uno; e dimenticarne uno non
# da' nessun errore, da' un merge che perde righe in silenzio.
JOIN_KEYS = ["league", "season", "home_team", "away_team"]


# Fuso orario in cui ciascuna fonte esprime gli orari di calcio d'inizio.
#
# NON E' UN DETTAGLIO. fbref pubblica l'orario nel fuso LOCALE DELLO STADIO,
# football-data.co.uk nel fuso del Regno Unito. Verificato su 2681 partite con
# orario su entrambe le fonti: la differenza e' esattamente 1 ora in OGNI mese
# dell'anno, inverno compreso — quindi non e' UTC contro UK (varierebbe con
# l'ora legale), e' Italia contro UK. Convertendo entrambe con questi fusi, i
# due orari coincidono al minuto sul 99.5% delle partite.
#
# Trattare l'orario di fbref come UTC sposta il calcio d'inizio di due ore in
# avanti (in estate) e fa passare per valida una previsione fatta a partita
# gia' iniziata. E' successo davvero, su due righe del registro.
LEAGUE_TIMEZONE = {
    "ITA-Serie A": "Europe/Rome",
    "ENG-Premier League": "Europe/London",
    "ESP-La Liga": "Europe/Madrid",
    "GER-Bundesliga": "Europe/Berlin",
    "FRA-Ligue 1": "Europe/Paris",
}

# ---------------------------------------------------------------------------
# Quote delle partite in arrivo
# ---------------------------------------------------------------------------

# football-data.co.uk pubblica in un unico file le partite del turno imminente
# di tutti i campionati che copre, con le quote di apertura.
FIXTURES_URL = "https://www.football-data.co.uk/fixtures.csv"

# Codice 'Div' di football-data -> nome lega di soccerdata. Il file dei
# fixture non ha una colonna lega leggibile: ha questi codici.
FOOTBALL_DATA_DIV = {
    "I1": "ITA-Serie A",
    "E0": "ENG-Premier League",
    "SP1": "ESP-La Liga",
    "D1": "GER-Bundesliga",
    "F1": "FRA-Ligue 1",
}

# Lega -> codice ESPN, per lo stage `scorers` (marcatori e assist partita per
# partita). E' il ripiego di Understat per la classifica marcatori: Understat
# e' rimasto giu' dal 31 ottobre al 11 dicembre 2026 ("We will come back
# soon" su tutto il sito), e FBref ha le statistiche giocatore ferme a tre
# giornate. ESPN non ha xG, ma gol, assist, rigori e autogol si'.
ESPN_LEAGUE = {
    "ITA-Serie A": "ita.1",
    "ENG-Premier League": "eng.1",
    "ESP-La Liga": "esp.1",
    "GER-Bundesliga": "ger.1",
    "FRA-Ligue 1": "fra.1",
}

# ---------------------------------------------------------------------------
# Coppe europee: il pezzo che manca al blocco A
# ---------------------------------------------------------------------------

# `fbref_schedule` contiene la sola Serie A, quindi una partita di Champions
# del martedi' non compare da nessuna parte e la congestione da coppa e'
# invisibile. Queste tre competizioni la rendono visibile.
#
# I nomi a destra sono quelli ESATTI della pagina fbref.com/en/comps/ — non
# "Champions League" ne' "UCL": soccerdata aggancia per stringa e uno scarto
# di una parola non da' errore, da' zero righe. Le chiavi a sinistra sono
# nuove, quindi aggiungerle a LEAGUE_DICT non sovrascrive nessuna lega
# esistente (soccerdata fa `dict.update` al primo livello).
#
# La Conference League esiste solo dal 2021/22: sulle stagioni precedenti
# restituisce vuoto, e va bene cosi'.
FBREF_CUPS = {
    "UEFA-Champions League": "UEFA Champions League",
    "UEFA-Europa League": "UEFA Europa League",
    "UEFA-Conference League": "UEFA Conference League",
}

# ---------------------------------------------------------------------------
# WhoScored: nomi di regione localizzati
# ---------------------------------------------------------------------------

# WhoScored serve le pagine nella lingua dedotta dalla GEOLOCALIZZAZIONE di chi
# chiama. Da un IP italiano la regione si chiama "Italia", non "Italy", e la
# mappa interna di soccerdata — che si aspetta "Italy - Serie A" — non aggancia
# piu' niente. L'errore non dice questo: dice
#   KeyError: "None of [Index(['ITA-Serie A'])] are in the [index]"
# che sembra una lega non supportata, mentre la lega c'e' e si chiama in
# un'altra lingua.
#
# Qui si sovrascrive SOLO il campo WhoScored del dizionario leghe, a runtime e
# dentro il progetto: scrivere in ~/soccerdata/config/league_dict.json
# rimpiazzerebbe l'intera voce della lega (soccerdata fa `dict.update` al primo
# livello) e romperebbe anche FBref, Understat e MatchHistory.
#
# Se un giorno le pagine tornassero in inglese, questa mappa va svuotata: il
# controllo in `ingest.applica_locale_whoscored` avvisa quando una voce non
# corrisponde a nessuna regione vista nel catalogo.
WHOSCORED_LEAGUE_OVERRIDE = {
    "ITA-Serie A": "Italia - Serie A",
    "ENG-Premier League": "Inghilterra - Premier League",
    "ESP-La Liga": "Spagna - LaLiga",
    "GER-Bundesliga": "Germania - Bundesliga",
    "FRA-Ligue 1": "Francia - Ligue 1",
}

# Oltre questa eta' lo snapshot delle quote e' sospetto: il file copre il turno
# imminente e viene rigenerato ogni settimana, quindi tre giorni sono gia'
# tanti. Non blocca, avvisa.
FIXTURES_MAX_AGE_DAYS = 3

# ---------------------------------------------------------------------------
# Parametri di modellazione
# ---------------------------------------------------------------------------

# Half-life in partite per le medie esponenziali della forma recente.
FORM_HALFLIFE = 6

# Finestra piu' lunga per le statistiche separate casa/trasferta,
# dove i campioni si dimezzano.
FORM_HALFLIFE_VENUE = 10

# Quota di regressione verso la media di lega applicata al confine di stagione.
# Rappresenta l'incertezza da mercato e cambi tecnici. Le finestre mobili NON
# si azzerano mai: si attenuano. Vedi sezione 14bis del documento master.
SEASON_REGRESSION = 0.30

# Quota equa minima per la sezione "selezioni con quota" del report. Sotto
# questo livello la vincita e' talmente piccola che la giocata non interessa
# nessuno, per quanto probabile sia.
#
# ATTENZIONE A COSA NON FA. Alzare la soglia NON migliora il valore atteso:
# il margine del book (5.19% misurato) e' identico su tutti i mercati derivati
# dalle stesse quote, quindi filtrare per quota sposta varianza e vincita
# potenziale, non il vantaggio — che resta negativo ovunque.
#
# 1.30 DAL 22 SETTEMBRE 2026 (era 1.50). Misurata sulle 1140 partite del test
# set, stesso codice della produzione (`report.selezioni` per scegliere,
# `backend/api/selections.resolve` per l'esito):
#
#     soglia   vinte   quota equa media   giornate tutte vinte
#      1.50     62%        1.62               0 su 114
#      1.40     68%        1.48               2 su 114
#      1.30     74%        1.36               3 su 114
#      1.20     81%        1.26              16 su 114
#
# 1.35 non compare perche' vince quanto 1.40 pagando meno. Il 63% osservato
# in produzione a 1.50 (10 su 16) coincideva con l'atteso.
#
# CAMBIARLA RICALCOLA ANCHE IL PASSATO. Le selezioni non si salvano, si
# ricalcolano dai lambda del registro: da oggi anche le giornate 3-5 mostrano
# le selezioni a 1.30, non quelle stampate allora a 1.50. E' voluto — il
# criterio e' esattamente la cosa che si vuole poter ritoccare — ma il
# cumulativo di stagione in dashboard cambia per questo, non perche' il
# modello abbia fatto meglio.
QUOTA_MINIMA_SELEZIONE = 1.30

# Numero massimo di gol per lato nella matrice dei risultati esatti.
MAX_GOALS = 10

# ---------------------------------------------------------------------------
# Protocollo di valutazione
# ---------------------------------------------------------------------------

# Stagioni di test. Sono le ultime tre concluse: si valuta sempre qui, e non si
# guarda nient'altro finche' non si e' finito di scegliere. La 2627 e' in corso
# (20 partite) e non fa da test: e' il set su cui si predice davvero.
TEST_SEASONS = ["2324", "2425", "2526"]

# Stagioni escluse dall'addestramento: la prima non ha storico ne' media di
# lega di riferimento (vedi `is_burn_in` in features/form.py).
BURN_IN_SEASONS = ["1415"]

# Finestra mobile del GLM Poisson, in partite di lega. Due stagioni: abbastanza
# da stimare 20 attacchi e 20 difese, abbastanza poco da seguire i cambi di
# rosa. E' il primo iperparametro da mettere in discussione.
GLM_WINDOW_MATCHES = 760

# Ridge minima sui coefficienti del GLM. Non serve a regolarizzare davvero, ma
# a rendere identificabile un modello dove intercetta, attacchi e difese sono
# collineari per costruzione.
GLM_RIDGE = 1e-3

# Correzione Dixon-Coles sui punteggi bassi, per i modelli che NON la stimano
# (M1, M2, M4). Zero significa due Poisson indipendenti. M3 non usa questo
# valore: stima il proprio rho insieme ad attacchi e difese.
# ATTENZIONE AL SEGNO: e' rho negativo ad alzare 0-0 e 1-1.
DC_RHO = 0.0

# M1 IN PARALLELO, CON I PAREGGI RIMESSI — dal 21 ottobre 2026.
# Due Poisson indipendenti tolgono 1.7 punti di pareggio alle quote da cui
# partono: M1 prevede il 24.1% di pareggi contro il 28.0% osservato sul test,
# con intervallo che esclude lo zero (experiments/output/riassunto_bias_gol.md).
# rho = -0.16 e' il minimo dell'RPS in validazione; sul test riporta i pareggi
# al 27.8% (IC dello scarto [-2.4, +3.0] punti), non peggiora l'RPS (-0.00040,
# IC [-0.00092, +0.00010]) e lascia l'over 2.5 identico al sesto decimale.
# Regole scritte prima: `experiments/rho_mercato.py`, esito in riassunto_rho.md.
#
# NON SOSTITUISCE M1: viene registrato ACCANTO, con una sua `model_version`
# ("M1 market-only (lambda, rho=-0.16)"). La serie 2026/27 e' iniziata con
# rho = 0 e non si spezza a meta' stagione; la linea principale, il report e
# l'API restano su DC_RHO. Il prezzo noto: la verosimiglianza del risultato
# esatto peggiora appena (-2.7457 -> -2.7473), quindi i punteggi esatti
# restano calcolati con DC_RHO.
M1_RHO_PARALLELO = -0.16

# Numero di bin per curve di calibrazione ed ECE.
CALIBRATION_BINS = 10

# RPS del benchmark market-only sul test set (2324-2526, 1140 partite).
# E' il riferimento contro cui si legge il track record di produzione: uno
# scarto persistente da questo valore non e' un modello che sbaglia, e' la
# pipeline che si comporta diversamente dal backtest.
TEST_RPS_REFERENCE = 0.1881

# Scarto dal riferimento sotto il quale non vale la pena accorgersi di niente.
# Serve a rispondere a "quante previsioni servono perche' il track record dica
# qualcosa": senza una tolleranza dichiarata, la domanda non ha risposta.
#
# 0.01 non e' arbitrario: e' un quarto della distanza fra il mercato (0.1881) e
# il pavimento delle frequenze di base (0.2291), ed e' piu' grande di QUALSIASI
# differenza misurata fra i modelli statistici provati (la maggiore, M2 contro
# il mercato, vale 0.0088). Una divergenza piu' piccola di cosi' fra produzione
# e backtest non cambierebbe nessuna decisione; una piu' grande vuol dire che
# la pipeline di produzione non sta facendo quello che faceva il backtest.
TRACK_TOLERANCE_RPS = 0.01

# Stagioni di validazione: qui si tarano gli iperparametri, mai sul test.
# Sono le due che precedono il test, quindi il taratura vede solo il passato.
VALIDATION_SEASONS = ["2122", "2223"]

# L'ORDINE IN CUI CONVIENE SCARICARE, CHE NON E' QUELLO CRONOLOGICO.
#
# Vale per gli stage lunghi e interrompibili — `missing` e `player_stats`, che
# su WhoScored costano ~11.6 secondi a partita, quindi ore. Uno scraping cosi'
# va potuto fermare in qualsiasi momento e avere gia' in mano qualcosa di
# misurabile; con l'ordine cronologico invece le prime ore se ne vanno sulle
# stagioni che contano meno.
#
# E' successo: un run di 15 ore e' stato fermato dopo tre stagioni, e le tre
# erano 1415 (burn-in, esclusa dall'addestramento per definizione), 1516 e
# 1617. Nessuna delle tre entra nella misura di un blocco, quindi il lavoro
# fatto non permetteva di decidere niente.
#
# L'ordine giusto segue il valore: prima il TEST, che e' dove un blocco si
# decide; poi la VALIDAZIONE, dove si tara; poi il resto dalla piu' recente
# alla piu' vecchia, perche' e' solo arricchimento del training e le stagioni
# vicine al test somigliano di piu' a quelle su cui si misura.
#
# Gli stage sono riprendibili (il file `*_viste.parquet` tiene le partite gia'
# interrogate), quindi cambiare l'ordine non rifa' niente di gia' fatto.
SEASONS_PRIORITA = [
    *TEST_SEASONS,
    *VALIDATION_SEASONS,
    *[s for s in reversed(SEASONS)
      if s not in TEST_SEASONS and s not in VALIDATION_SEASONS],
]

# Ricampionamenti del bootstrap a cluster sulle giornate.
BOOTSTRAP_SAMPLES = 10_000

# Griglia di half-life in GIORNI per il decadimento temporale di Dixon-Coles.
# Si sceglie sulla validazione. La griglia arriva fino a due anni perche' la
# prima versione si fermava a 180 e il minimo cadeva proprio li': scegliere il
# valore al bordo della griglia significa non aver ancora trovato il minimo.
DC_HALFLIFE_GRID = [30, 60, 90, 120, 180, 240, 365, 540, 730]

# Valore scelto sulla validazione (RPS 0.20051). Il minimo e' interno alla
# griglia e la curva e' piatta fra 180 e 540 giorni: la scelta esatta conta
# poco, quello che conta e' non stare sotto i 120.
DC_HALFLIFE = 240

# Iperparametri del GBM, scelti per ricerca casuale sulla validazione, uno per
# variante. Il numero di alberi NON e' qui: lo decide l'arresto anticipato sulla
# coda del training, con tetto a 3000 (che non viene mai raggiunto: le scelte
# stanno intorno ai 450).
# Si riottengono con: goalmodel gbm --tune
#
# NOTA SUI BORDI DELLO SPAZIO DI RICERCA. In entrambe le varianti la scelta
# tocca `num_leaves` al massimo (8) e `colsample_bytree` al minimo (0.6). Non
# si e' esteso lo spazio perche' la superficie e' piatta: fra la prima e la
# quinta configurazione ci sono 0.0003 di RPS, contro un'ampiezza tipica
# dell'intervallo appaiato di ~0.006. La scelta esatta dentro le prime cinque
# e' rumore. Se un giorno si estende, gli unici due parametri da muovere sono
# quelli, e solo quelli.
GBM_PARAMS_NO_MARKET = {
    "learning_rate": 0.03,
    "num_leaves": 8,
    "min_child_samples": 75,
    "colsample_bytree": 0.6,
    "subsample": 0.6,
    "reg_lambda": 20.0,
}
GBM_PARAMS_MARKET = {
    "learning_rate": 0.02,
    "num_leaves": 8,
    "min_child_samples": 75,
    "colsample_bytree": 0.6,
    "subsample": 0.7,
    "reg_lambda": 5.0,
}

# M5, il GBM ancorato al mercato via init_score. Regolarizzazione molto piu'
# forte: stima un residuo, e un residuo si sovradatta piu' facilmente di un
# livello. Lo spazio di ricerca e' stato esteso una volta (learning_rate giu',
# reg_lambda su) perche' le prime cinque scelte lo toccavano sistematicamente;
# estenderlo ha guadagnato 0.00006 di RPS e ha reso la superficie piatta
# (0.000025 fra le prime cinque), quindi non si estende oltre.
GBM_PARAMS_ANCHORED = {
    "learning_rate": 0.0025,
    "num_leaves": 4,
    "min_child_samples": 50,
    "colsample_bytree": 0.6,
    "subsample": 0.6,
    "reg_lambda": 50.0,
}

# Peso della miscela logaritmica di M6, stimato sulla sola validazione.
# 0 = mercato puro, 1 = GBM puro. La curva e' una U con minimo interno a 0.15;
# il guadagno rispetto al mercato puro e' pero' di soli 0.00011 di RPS.
BLEND_WEIGHT = 0.15
