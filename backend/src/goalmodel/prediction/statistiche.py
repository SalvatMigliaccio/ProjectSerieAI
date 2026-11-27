"""
Tiri, tiri in porta e angoli attesi per le partite in arrivo (modello STAT1).

NON E' IL TRACK RECORD. Il registro delle previsioni resta quello dei gol, con
le sue garanzie. Qui si scrive `processed/previsioni_statistiche` per la pagina
partita, con la stessa disciplina minima: la previsione si fa solo prima del
calcio d'inizio, e la PRIMA scritta per una partita resta — un rilancio non la
sostituisce con una piu' informata. Cosi' a fine stagione si potra' misurare
anche questo modello sulle sue previsioni vere.

STESSE FEATURE DELLA PREVISIONE DEI GOL. Le righe future si ottengono con
`predict.build_features`, accodandole allo storico, piu' la forma degli angoli
calcolata sullo stesso frame: nessuna logica di feature duplicata qui.

Lo lancia `predict_round` dopo il registro, in un processo a parte e mai in
modo fatale (`rounds.lancia_statistiche`). A mano:
    goalmodel statistiche            # previsione e scrittura
    goalmodel statistiche --dry-run  # stampa senza scrivere
"""

from __future__ import annotations

import argparse
import logging
from datetime import UTC, datetime

import pandas as pd

from .. import data, storage
from ..features import corners
from ..models import statistiche as st
from . import predict

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("prediction.statistiche")

NOME = "previsioni_statistiche"
CONTEGGI = ["HS", "AS", "HST", "AST", "HC", "AC"]


def prevedi(now: pd.Timestamp) -> pd.DataFrame:
    """Le partite future con quote, una riga per partita, valori attesi per lato."""
    fixtures = predict.load_fixtures(now)
    if fixtures.empty:
        return pd.DataFrame()
    played = predict.load_played(now)
    fixtures = predict.attach_odds(fixtures.reset_index(drop=True), data.load_master())

    feats = predict.build_features(played, fixtures)
    tutte = pd.concat([played, fixtures.drop(columns=["kickoff", "odds_from"], errors="ignore")],
                      ignore_index=True, sort=False)
    feats = feats.merge(corners.build(tutte), on=st.KEYS, how="left", validate="one_to_one")
    feats = feats.merge(played[st.KEYS + CONTEGGI], on=st.KEYS, how="left", validate="one_to_one")

    chiavi_future = fixtures[st.KEYS].assign(_futura=True)
    feats = feats.merge(chiavi_future, on=st.KEYS, how="left")
    futura = feats["_futura"].fillna(False).astype(bool)

    storico = feats[~futura & ~feats["is_burn_in"].fillna(False).astype(bool)]
    # Si predice solo cio' che M1 predice: senza quote mancano i lambda del
    # mercato, la feature piu' informativa, e il valore sarebbe di un altro modello.
    future = feats[futura & feats["mkt_lambda_home"].notna()]
    if future.empty:
        log.info("nessuna partita futura con quote: niente da prevedere")
        return pd.DataFrame()

    modello = st.ModelloStatistiche(seed=0).fit(st.righe_squadra(storico))
    log.info("alberi per statistica: %s", modello.alberi)
    pred = modello.predict(st.righe_squadra(future))

    wide = future[st.KEYS].copy().reset_index(drop=True)
    for lato in ("home", "away"):
        parte = pred[pred["side"] == lato].reset_index(drop=True)
        for nome in st.TARGET:
            wide[f"{lato}_{nome}"] = parte[nome].to_numpy()
    ko = fixtures.set_index(st.KEYS)["kickoff"]
    wide["kickoff_utc"] = wide.set_index(st.KEYS).index.map(ko)
    wide["predicted_at"] = now
    wide["model_version"] = st.MODEL_VERSION
    if not (pd.to_datetime(wide["kickoff_utc"], utc=True) > now).all():
        raise ValueError("una previsione di tiri/angoli non precede il calcio d'inizio")
    return wide


def scrivi(nuove: pd.DataFrame) -> tuple[int, int]:
    """Accoda le partite non ancora previste. Restituisce (scritte, gia' presenti)."""
    vecchie = storage.leggi_opzionale("processed", NOME)
    if vecchie is None or vecchie.empty:
        storage.scrivi("processed", NOME, nuove)
        return len(nuove), 0
    vecchie["season"] = vecchie["season"].astype(str)
    gia = vecchie.merge(nuove[st.KEYS], on=st.KEYS, how="inner")
    da_aggiungere = nuove.merge(gia[st.KEYS], on=st.KEYS, how="left", indicator=True)
    da_aggiungere = da_aggiungere[da_aggiungere["_merge"] == "left_only"].drop(columns="_merge")
    if not da_aggiungere.empty:
        storage.scrivi("processed", NOME, pd.concat([vecchie, da_aggiungere], ignore_index=True))
    return len(da_aggiungere), len(gia)


def main() -> None:
    ap = argparse.ArgumentParser(description="Tiri e angoli attesi per le partite in arrivo")
    ap.add_argument("--dry-run", action="store_true", help="stampa senza scrivere")
    args = ap.parse_args()

    now = pd.Timestamp(datetime.now(UTC))
    nuove = prevedi(now)
    if nuove.empty:
        return
    nuove["season"] = nuove["season"].astype(str)
    colonne = ["home_team", "away_team"] + [f"{lato}_{n}" for n in st.TARGET for lato in ("home", "away")]
    print(nuove[colonne].round(1).to_string(index=False))
    if args.dry_run:
        log.info("dry-run: niente scritto")
        return
    scritte, gia = scrivi(nuove)
    log.info("previsioni tiri/angoli: %d nuove, %d gia' presenti (non riscritte)", scritte, gia)


if __name__ == "__main__":
    main()
