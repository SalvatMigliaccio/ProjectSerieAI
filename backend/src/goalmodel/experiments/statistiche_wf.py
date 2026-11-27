"""
Walk-forward del modello di tiri e angoli (`models/statistiche.py`).

DOMANDA. Il modello prevede tiri, tiri in porta e angoli meglio delle medie
mobili che la pagina partita mostrava? Se no, in pagina restano le medie.

REGOLE SCRITTE PRIMA DEI NUMERI (27 novembre 2026)
  * metrica: devianza di Poisson media per squadra-partita, il confronto e'
    appaiato (modello - baseline) riga per riga;
  * intervallo: bootstrap a cluster sulla giornata, come per i gol;
  * una statistica va in pagina come previsione solo se l'intervallo della
    differenza sta TUTTO sotto zero. Altrimenti per quella statistica la
    pagina mostra la media, dichiarata come tale;
  * test: Serie A 2023/24-2025/26 (`config.TEST_SEASONS`), lo stesso dei gol.
    Training: Big 5, senza burn-in, solo partite con data PRECEDENTE al blocco.

UN BLOCCO E' UN MESE DI CALENDARIO, NON UNA GIORNATA. Tre modelli per blocco
su ~40mila righe-squadra: per giornata sarebbero 342 addestramenti. Riaddestrare
meno spesso e' un'approssimazione PRUDENTE — il modello vede meno informazione
della produzione, che riaddestra a ogni giornata — quindi se batte la baseline
qui, la batte anche li'.

Uso:
    python -m goalmodel.experiments.statistiche_wf
"""

from __future__ import annotations

import argparse
import logging

import numpy as np
import pandas as pd

from .. import config, data
from ..evaluation.evaluate import cluster_bootstrap
from ..features import corners
from ..features.dataset import load_dataset
from ..models import statistiche as st
from . import percorso, proteggi_produzione

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
log = logging.getLogger("statistiche_wf")

CONTEGGI = ["HS", "AS", "HST", "AST", "HC", "AC"]


def dataset() -> pd.DataFrame:
    """Il dataset dei gol, piu' i tre conteggi grezzi e la forma degli angoli."""
    df = load_dataset()
    master = data.load_master()
    df = df.merge(master[st.KEYS + CONTEGGI], on=st.KEYS, how="left", validate="one_to_one")
    df = df.merge(corners.build(master), on=st.KEYS, how="left", validate="one_to_one")
    return df


def walk_forward(df: pd.DataFrame) -> pd.DataFrame:
    played = df[df["FTHG"].notna()].copy()
    played["date"] = pd.to_datetime(played["date"])
    burn = played["season"].astype(str).isin(config.BURN_IN_SEASONS)
    if "is_burn_in" in played:
        burn |= played["is_burn_in"].fillna(False).astype(bool)

    test = played[played["league"].isin(config.LEAGUES_PRODUZIONE)
                  & played["season"].astype(str).isin(config.TEST_SEASONS)]
    mesi = test["date"].dt.to_period("M")
    righe_tutte = st.righe_squadra(played)
    righe_tutte["burn"] = np.repeat(burn.to_numpy()[None, :], 2, axis=0).ravel()

    esiti = []
    for i, mese in enumerate(sorted(mesi.unique())):
        blocco = test[mesi == mese]
        inizio = blocco["date"].min()
        train = righe_tutte[(righe_tutte["date"] < inizio) & ~righe_tutte["burn"]]
        if not (train["date"] < inizio).all():
            raise ValueError("training con date non precedenti al blocco")
        modello = st.ModelloStatistiche(seed=0).fit(train)
        righe = st.righe_squadra(blocco)
        pred = modello.predict(righe)
        out = righe[st.KEYS + ["side", "date"]].copy()
        out["matchday"] = np.tile(blocco["matchday"].to_numpy(), 2)
        for nome in st.TARGET:
            out[f"y_{nome}"] = righe[f"y_{nome}"].to_numpy()
            out[f"m_{nome}"] = pred[nome].to_numpy()
            out[f"b_{nome}"] = st.baseline(righe, nome)
        esiti.append(out)
        log.info("blocco %2d %s: %d partite, alberi %s", i + 1, mese, len(blocco), modello.alberi)
    return pd.concat(esiti, ignore_index=True)


def riassunto(res: pd.DataFrame) -> str:
    cluster = res["season"].astype(str) + "-" + res["matchday"].astype(str)
    righe = ["| statistica | media reale | MAE baseline | MAE modello | devianza baseline | "
             "devianza modello | differenza | IC 95% | verdetto |",
             "|---|---|---|---|---|---|---|---|---|"]
    for nome in st.TARGET:
        y = res[f"y_{nome}"].to_numpy(float)
        m = res[f"m_{nome}"].to_numpy(float)
        b = res[f"b_{nome}"].to_numpy(float)
        ok = ~(np.isnan(y) | np.isnan(m) | np.isnan(b))
        dm = st.poisson_deviance(y[ok], m[ok])
        db = st.poisson_deviance(y[ok], b[ok])
        ci = cluster_bootstrap(dm - db, cluster.to_numpy()[ok])
        lo, hi = ci["ic_basso"], ci["ic_alto"]
        verdetto = "in pagina come previsione" if hi < 0 else "resta la media"
        righe.append(
            f"| {nome} | {y[ok].mean():.2f} | {np.abs(y[ok] - b[ok]).mean():.3f} | "
            f"{np.abs(y[ok] - m[ok]).mean():.3f} | {db.mean():.4f} | {dm.mean():.4f} | "
            f"{(dm - db).mean():+.4f} | [{lo:+.4f}, {hi:+.4f}] | {verdetto} |")
    n = len(res) // 2
    return (f"# Tiri e angoli: modello contro medie mobili\n\n"
            f"Serie A {', '.join(config.TEST_SEASONS)}, {n} partite, {2 * n} righe-squadra, "
            f"blocchi mensili, training Big 5. Differenza = modello - baseline "
            f"(negativa = meglio il modello), bootstrap a cluster sulla giornata.\n\n"
            + "\n".join(righe) + "\n")


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[1]).parse_args()
    proteggi_produzione()
    res = walk_forward(dataset())
    res.to_parquet(percorso("statistiche_wf.parquet"), index=False)
    testo = riassunto(res)
    percorso("riassunto_statistiche.md").write_text(testo, encoding="utf-8")
    print(testo)


if __name__ == "__main__":
    main()
