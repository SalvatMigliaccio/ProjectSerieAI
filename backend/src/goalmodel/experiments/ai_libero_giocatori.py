"""
Il blocco giocatori (assenze, peso degli assenti) migliora il modello AI libero?

DOMANDA (2 dicembre 2026). Il modello AI dell'app e' M4 libero dal mercato
(`prediction/ai.py`). L'utente vuole che usi anche infortuni e prestazioni dei
giocatori, e vuole poterlo scrivere in pagina: lo si scrive solo se e' vero E
se serve.

REGOLE SCRITTE PRIMA DEI NUMERI
  * confronto ANNIDATO: lo stesso `PoissonGBM(use_market=False,
    **GBM_PARAMS_NO_MARKET)` con e senza le nove colonne di GIOCATORI, sulle
    stesse partite, walk-forward per giornata sul test (`config.TEST_SEASONS`);
  * RPS, differenza appaiata (con - senza), bootstrap a cluster sulla
    giornata;
  * il blocco entra nel modello AI solo se l'intervallo sta TUTTO sotto zero.
    Altrimenti resta fuori, e la pagina non cita infortuni ne' giocatori;
  * il riferimento del mercato (M1b) e' riportato per il livello, non decide.

Su M5 ancorato lo stesso blocco aveva dato -0.00027 [-0.00054, -0.00001]: un
modello che parte da zero ha piu' spazio da recuperare, quindi l'effetto
atteso qui e' piu' grande, non piu' piccolo.

Uso:
    python -m goalmodel.experiments.ai_libero_giocatori
"""

from __future__ import annotations

import argparse
import logging

from .. import config
from ..evaluation.evaluate import paired_pairs, walk_forward
from ..features import sets as sets_mod
from ..features.dataset import load_dataset
from ..models.baseline import MarketDirect
from ..models.gbm import FUORI_DAL_MODELLO, PoissonGBM
from . import percorso, proteggi_produzione

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("ai_libero_giocatori")


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[1]).parse_args()
    proteggi_produzione()

    df = load_dataset()
    giocatori = [c for c in sets_mod.SETS["GIOCATORI"].colonne if c in df.columns]
    if len(giocatori) != len(sets_mod.SETS["GIOCATORI"].colonne):
        raise ValueError(f"colonne GIOCATORI mancanti dal dataset: {giocatori}")

    senza = PoissonGBM(use_market=False, escludi=tuple(set(FUORI_DAL_MODELLO) | set(giocatori)),
                       **config.GBM_PARAMS_NO_MARKET)
    senza.suffisso = " (AI libero, senza giocatori)"
    con = PoissonGBM(use_market=False, escludi=tuple(set(FUORI_DAL_MODELLO) - set(giocatori)),
                     **config.GBM_PARAMS_NO_MARKET)
    con.suffisso = " (AI libero, con giocatori)"

    preds = walk_forward(df, [MarketDirect(), senza, con])
    preds.to_parquet(percorso("ai_libero_giocatori.parquet"), index=False)
    coppie = paired_pairs(preds, [(con.name, senza.name),
                                  (senza.name, "M1b market-only (diretto)"),
                                  (con.name, "M1b market-only (diretto)")])
    testo = ("# Modello AI libero: con e senza il blocco giocatori\n\n"
             "Walk-forward per giornata, test " + ", ".join(config.TEST_SEASONS)
             + ". Differenza = primo - secondo (negativa = meglio il primo), "
             "bootstrap a cluster sulla giornata. Decide la prima riga.\n\n"
             + coppie.to_string(index=False) + "\n")
    percorso("riassunto_ai_libero_giocatori.md").write_text(testo, encoding="utf-8")
    print(testo)


if __name__ == "__main__":
    main()
