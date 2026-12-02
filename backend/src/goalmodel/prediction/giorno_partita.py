"""
Il giorno della partita: assenti aggiornati e M5 con le assenze, IN PARALLELO.

PERCHE' ESISTE. Le ipotesi pre-registrate sul blocco giocatori (CLAUDE.md,
"Ipotesi PRE-REGISTRATE" n.1) si possono testare solo su dati che nessun
modello ha visto: la stagione 2026/27, previsione per previsione, prima del
fischio. Finora non si poteva, perche' per una partita futura le assenze non
c'erano. Ora lo snapshot `whoscored_missing_turno` le porta, e questo comando
registra accanto a M1, con `model_version` propri, tre versioni:

  M5 [BASE]                        il riferimento del confronto annidato
  M5 [BASE+GIOCATORI]              la specifica originale del blocco B
  M5 [BASE+GIOCATORI simmetrico]   l'ipotesi pre-registrata n.1, senza le due
                                   quote di minuti per lato

tutte come media di 5 semi, sulle stesse partite e allo stesso istante. A fine
stagione il confronto e' quello scritto nella pre-registrazione: con assenze
contro BASE, appaiato. M1 non cambia e la produzione resta su M1.

PERCHE' NON IL VENERDI'. Il modello e' addestrato sulle liste FINALI prima
della partita; il venerdi' le liste di domenica e lunedi' sono spesso ancora
vuote (27/11/2026: Sassuolo-Napoli a zero), e una lista vuota verrebbe letta
come "rosa al completo". Quindi:
  * si predicono solo le partite che iniziano entro `FINESTRA_ORE` ore;
  * lo snapshot si riscarica PRIMA di ogni passata, e una partita si predice
    solo se lo snapshot e' di questa passata (`downloaded_at` recente) e la
    copre;
  * la prima previsione registrata resta (registro append-only): i lanci
    successivi saltano le partite gia' fatte.
Lanciato ogni due ore nei giorni di partita (attivita' "AI_Naples
giorno_partita"), la previsione cade fra 10 e 12 ore prima del fischio.

ADDESTRAMENTO SULLA SOLA SERIE A, come quando le ipotesi sono state
registrate (prima che il dataset diventasse Big 5): le assenze esistono solo
per la Serie A, e allargare il training cambierebbe la specifica.

Uso:
    goalmodel giorno-partita             # aggiorna gli assenti e registra
    goalmodel giorno-partita --dry-run   # tutto tranne scrivere nel registro
    goalmodel giorno-partita --senza-ingest
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from datetime import UTC, datetime

import pandas as pd

from .. import config, data, registro, storage
from ..features import players
from ..features.dataset import load_dataset
from ..models.ancorati import M5MediaSemi
from . import predict

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("giorno_partita")

KEYS = config.JOIN_KEYS
FINESTRA_ORE = 12
# Lo snapshot vale per questa passata solo se e' stato scaricato da poco: se il
# download e' fallito, quello vecchio (magari del venerdi') non va usato.
SNAPSHOT_MAX_ORE = 2
# Oltre questo tempo lo scaricamento degli assenti si interrompe. Misurato il
# 27/11: 4 minuti per una giornata intera; dal 28 al 30 novembre, con una
# richiesta ogni due ore, WhoScored ha tenuto appese le passate per 11 ore e
# oltre (un captcha a cui in headless nessuno risponde), e lo scheduler non
# avvia una passata nuova finche' la vecchia e' viva: sette partite perse.
TIMEOUT_ASSENTI_MIN = 20
SUFFISSO = " · pre-gara"
SIMMETRICO = ("home_quota_minuti_assenti", "away_quota_minuti_assenti")


def modelli() -> list[M5MediaSemi]:
    """Le tre versioni, con un `model_version` che dice quando sono scritte."""
    out = [
        M5MediaSemi(["BASE"]),
        M5MediaSemi(["BASE", "GIOCATORI"]),
        M5MediaSemi(["BASE", "GIOCATORI"], togli=SIMMETRICO,
                    etichetta="BASE+GIOCATORI simmetrico"),
    ]
    for m in out:
        m._name = m.name + SUFFISSO
    return out


def aggiorna_snapshot() -> int:
    """
    Gli assenti delle sole partite in finestra, in un processo a parte e con un
    tempo massimo: Selenium non deve ne' far cadere ne' tenere appeso questo.
    """
    comando = [sys.executable, "-m", "goalmodel.ingest", "--stage", "missing_turno",
               "--finestra-ore", str(FINESTRA_ORE)]
    log.info("--- assenti: ingest --stage missing_turno --finestra-ore %d", FINESTRA_ORE)
    try:
        # Lista fissa: sys.executable, un modulo costante, un intero nostro.
        return subprocess.run(comando, check=False,  # noqa: S603
                              timeout=TIMEOUT_ASSENTI_MIN * 60).returncode
    except subprocess.TimeoutExpired:
        # Il processo figlio e' terminato; un Chrome orfano puo' restare, ma
        # non blocca le passate successive. Lo snapshot resta quello di prima,
        # e le partite che non ha rinfrescato non si predicono (sotto).
        log.warning("assenti non aggiornati: WhoScored oltre %d minuti, interrotto",
                    TIMEOUT_ASSENTI_MIN)
        return -2
    except OSError as exc:
        log.warning("assenti non aggiornati: %s", exc)
        return -1


def partite_in_finestra(now: pd.Timestamp) -> pd.DataFrame:
    fixtures = predict.load_fixtures(now)
    limite = now + pd.Timedelta(hours=FINESTRA_ORE)
    return fixtures[(fixtures["kickoff"] > now) & (fixtures["kickoff"] <= limite)]


def coperte_dallo_snapshot(fixtures: pd.DataFrame, now: pd.Timestamp
                           ) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """
    Le partite la cui lista e' stata scaricata DA QUESTA PASSATA, e lo snapshot.

    La freschezza si giudica PER PARTITA: lo snapshot si aggiorna partita per
    partita, e una lista del venerdi' accanto a una fresca non deve passare
    perche' il file, nel suo insieme, e' recente.
    """
    snap = storage.leggi_opzionale("raw", "whoscored_missing_turno")
    if snap is None or snap.empty:
        log.warning("nessuno snapshot degli assenti: niente da predire")
        return fixtures.iloc[0:0], None
    snap["season"] = snap["season"].astype(str)
    snap["_scaricato"] = pd.to_datetime(snap["downloaded_at"], utc=True)
    fresche = (snap[snap["_scaricato"] >= now - pd.Timedelta(hours=SNAPSHOT_MAX_ORE)]
               [KEYS].drop_duplicates())
    coperte = fixtures.merge(fresche, on=KEYS, how="inner")
    fuori = len(fixtures) - len(coperte)
    if fuori:
        log.warning("%d partite in finestra senza una lista fresca degli assenti: saltate",
                    fuori)
    return coperte, snap.drop(columns="_scaricato")


def feature_future(played: pd.DataFrame, fixtures: pd.DataFrame,
                   snap: pd.DataFrame) -> pd.DataFrame:
    """Le feature di M1/M5 (`predict.build_features`) piu' il blocco giocatori."""
    feats = predict.build_features(played, fixtures)
    tutte = pd.concat([played, fixtures.drop(columns=["kickoff", "odds_from"], errors="ignore")],
                      ignore_index=True, sort=False)
    assenze = pd.concat([players.carica_assenze(), players.assenze_da_snapshot(snap)],
                        ignore_index=True, sort=False)
    blocco = players.build(tutte, save=False, assenze=assenze)
    blocco = blocco.drop(columns=["date"], errors="ignore")
    return feats.merge(blocco, on=KEYS, how="left", validate="one_to_one")


def run(dry_run: bool = False, ingest: bool = True) -> int:
    now = pd.Timestamp(datetime.now(UTC))
    fixtures = partite_in_finestra(now)
    if fixtures.empty:
        log.info("nessuna partita nelle prossime %d ore: niente da fare", FINESTRA_ORE)
        return 0

    versioni = modelli()
    da_fare = [m for m in versioni
               if not {tuple(map(str, k)) for k in fixtures[KEYS].to_numpy()}
               <= predict.already_logged(m.name)]
    if not da_fare:
        log.info("tutte le %d partite in finestra sono gia' registrate", len(fixtures))
        return 0

    # Qui e non prima: senza niente da scrivere un database spento non e'
    # un errore di questo comando, che gira ogni due ore.
    if not dry_run:
        try:
            registro.controlla_database()
        except registro.DatabaseIrraggiungibile as exc:
            log.error("%s", exc)
            return 1

    if ingest:
        aggiorna_snapshot()
    fixtures, snap = coperte_dallo_snapshot(fixtures, now)
    if fixtures.empty:
        return 0

    played = predict.load_played(now)
    played_all = data.load_master()
    fixtures = predict.attach_odds(fixtures.reset_index(drop=True), played_all)
    feats = feature_future(played, fixtures, snap)

    storico = load_dataset()
    train = storico[storico["FTR"].notna()
                    & storico["league"].isin(config.LEAGUES_PRODUZIONE)
                    & ~storico["season"].astype(str).isin(config.BURN_IN_SEASONS)
                    & (pd.to_datetime(storico["date"]) < now.tz_convert(None))]
    log.info("addestramento: %d partite di %s", len(train), ", ".join(config.LEAGUES_PRODUZIONE))

    for modello in da_fare:
        modello.fit(train)
        preds, _ = predict.predict_fixtures(fixtures, feats, played_all, modello)
        if preds.empty:
            log.warning("%s: nessuna partita con quote", modello.name)
            continue
        if not (preds["kickoff"] > now).all():
            raise ValueError(f"{modello.name}: previsione a {now} non precede il calcio d'inizio")
        righe = preds[["home_team", "away_team", "lambda_home", "lambda_away",
                       "p_home", "p_draw", "p_away"]].round(3)
        print(f"\n{modello.name}\n{righe.to_string(index=False)}")
        if dry_run:
            continue
        scritte, gia = predict.append_log(preds, modello.name, now)
        log.info("%s: %d scritte, %d gia' presenti", modello.name, scritte, gia)
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="M5 con le assenze, a ridosso del fischio")
    ap.add_argument("--dry-run", action="store_true", help="non scrivere nel registro")
    ap.add_argument("--senza-ingest", action="store_true",
                    help="non riscaricare gli assenti (usa lo snapshot se e' recente)")
    args = ap.parse_args()
    pd.set_option("display.width", 200)
    sys.exit(run(dry_run=args.dry_run, ingest=not args.senza_ingest))


if __name__ == "__main__":
    main()
