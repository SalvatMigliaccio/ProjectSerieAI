"""
Il modello AI nel registro, accanto a M1: il secondo track record.

DAL 27 NOVEMBRE 2026, SERA: IL MODELLO AI E' M4 LIBERO DAL MERCATO, non piu'
M5. Decisione dell'utente, presa conoscendo il costo misurato: sul test set
(1140 partite) M4 senza mercato fa RPS 0.1944 contro 0.1881 del mercato,
+0.0063 con intervallo [+0.0034, +0.0092] — peggiore, in modo netto. Il
motivo della scelta e' che sia un'opinione DAVVERO diversa dalle quote: M5,
partendo dal mercato, ne restava a pochi millesimi su ogni partita. La serie
di M5 della giornata 13 resta nel registro come storico, sotto il suo nome.

SPECIFICA: `PoissonGBM(use_market=False, **GBM_PARAMS_NO_MARKET)`, cioe'
proprio quella misurata. Nessuna colonna di mercato (`form_features` scarta
`mkt_*`); fuori anche il blocco giocatori, che sulle partite future del
venerdi' sarebbe vuoto mentre in addestramento e' pieno.

--- Quanto segue descriveva M5, e vale identico per M4 ---

DECISIONE DEL 27 NOVEMBRE 2026. M1 e M5 hanno ciascuno un track record
ufficiale, mostrati affiancati con pari peso. Fino a qui M5 scriveva solo un
CSV in `experiments/output/` (`predici_gbm`), che si sovrascriveva a ogni
rilancio e non aveva nessun controllo sul calcio d'inizio: andava bene per una
diagnostica, non per un track record. Da qui M5 passa dal registro, con le
stesse garanzie di M1: append-only, prima del fischio, la prima riga resta.

COSA NON CAMBIA. La regola di promozione in CLAUDE.md: M5 sul test set e'
indistinguibile dal mercato, quindi le selezioni dichiarate (`/api/picks`,
`predict_round`) e l'archivio di giornata restano di M1. M5 ha la sua serie,
non prende il posto dell'altra. A fine stagione le due serie si confrontano
appaiate, come per M1 con rho=-0.16.

STESSA SPECIFICA DI PRIMA: `M5MediaSemi(["BASE"])`, cinque semi, addestrato su
tutto lo storico giocato (senza burn-in) fino a adesso. Stesse partite, stesse
quote e stesse feature di M1, perche' passa da `predict.run`.

Lo lancia `predict_round` dopo il registro di M1, in un processo a parte e mai
in modo fatale (`rounds.lancia_m5`). A mano:
    goalmodel ai --matchday 14
    goalmodel ai --matchday 14 --dry-run
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import UTC, datetime

import pandas as pd

from .. import config, registro
from ..features import sets as sets_mod
from ..features.dataset import load_dataset
from ..models.gbm import FUORI_DAL_MODELLO, PoissonGBM
from . import predict

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("prediction.ai")

# Il `model_version` della serie ufficiale del modello AI. L'API lo cerca per nome
# (`backend/api/ml.py`): cambiarlo spezza la serie.
MODEL_VERSION = "M4 AI libero (solo forma, senza quote)"
# La serie precedente (giornata 13), lasciata nel registro come storico.
MODEL_VERSION_M5 = "M5 AI (media 5 semi, BASE)"


class AILibero(PoissonGBM):
    """M4 senza mercato con il nome della serie ufficiale."""

    @property
    def name(self) -> str:
        return MODEL_VERSION


def modello() -> AILibero:
    escludi = tuple(sorted(set(FUORI_DAL_MODELLO)
                           | set(sets_mod.SETS["GIOCATORI"].colonne)))
    return AILibero(use_market=False, escludi=escludi, **config.GBM_PARAMS_NO_MARKET)


def run(matchday: int, dry_run: bool = False) -> int:
    now = pd.Timestamp(datetime.now(UTC))
    if not dry_run:
        try:
            registro.controlla_database()
        except registro.DatabaseIrraggiungibile as exc:
            log.error("%s", exc)
            return 1
    storico = load_dataset()
    train = storico[storico["FTR"].notna()
                    & ~storico["season"].astype(str).isin(config.BURN_IN_SEASONS)
                    & (pd.to_datetime(storico["date"]) < now.tz_convert(None))]
    log.info("addestro il modello AI libero su %d partite giocate", len(train))
    m = modello().fit(train)

    # `predict.run` fa tutto il resto come per M1: calendario, quote, feature,
    # controllo sul calcio d'inizio (con raise) e scrittura append-only.
    esito = predict.run(matchday=matchday, model=m, dry_run=dry_run, quiet=True)
    if esito.preds.empty:
        log.info("giornata %d: nessuna partita con quote da predire", matchday)
        return 0
    righe = esito.preds[["home_team", "away_team", "lambda_home", "lambda_away",
                         "p_home", "p_draw", "p_away"]].round(3)
    print(righe.to_string(index=False))
    log.info("AI giornata %d: %d scritte, %d gia' presenti", matchday,
             esito.scritte, esito.duplicate)
    return 0


def main() -> None:
    ap = argparse.ArgumentParser(description="Il modello AI nel registro, accanto a M1")
    ap.add_argument("--matchday", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true", help="non scrivere nel registro")
    args = ap.parse_args()
    pd.set_option("display.width", 200)
    sys.exit(run(args.matchday, dry_run=args.dry_run))


if __name__ == "__main__":
    main()
