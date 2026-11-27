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

VARIANTE `--assenti` (27 novembre 2026, regole scritte prima dei numeri)
  * domanda: le assenze (blocco GIOCATORI) migliorano STAT1? Confronto
    ANNIDATO STAT1+assenze - STAT1, sulle stesse righe-squadra;
  * STAT1 base non si riaddestra: si rilegge `statistiche_wf.parquet`, che lo
    stesso seme rende identico;
  * per ogni statistica le assenze entrano nel modello di produzione solo se
    l'intervallo della differenza annidata sta TUTTO sotto zero;
  * avvertenza nota (CLAUDE.md, blocco B): le assenze sono NaN prima del
    2021/22, e la separazione "so / non so" coincide col tempo.

Uso:
    python -m goalmodel.experiments.statistiche_wf
    python -m goalmodel.experiments.statistiche_wf --assenti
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


def walk_forward(df: pd.DataFrame, con_assenti: bool = False) -> pd.DataFrame:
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
        modello = st.ModelloStatistiche(seed=0, con_assenti=con_assenti).fit(train)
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


def riassunto_assenti(base: pd.DataFrame, var: pd.DataFrame) -> str:
    """Annidato: STAT1+assenze - STAT1 sulle stesse righe."""
    chiavi = st.KEYS + ["side"]
    m = base.merge(var[chiavi + [f"m_{n}" for n in st.TARGET]], on=chiavi,
                   suffixes=("", "_ass"), validate="one_to_one")
    cluster = (m["season"].astype(str) + "-" + m["matchday"].astype(str)).to_numpy()
    righe = ["| statistica | devianza STAT1 | devianza +assenze | differenza | IC 95% | verdetto |",
             "|---|---|---|---|---|---|"]
    for nome in st.TARGET:
        y = m[f"y_{nome}"].to_numpy(float)
        d0 = st.poisson_deviance(y, m[f"m_{nome}"].to_numpy(float))
        d1 = st.poisson_deviance(y, m[f"m_{nome}_ass"].to_numpy(float))
        ok = ~(np.isnan(d0) | np.isnan(d1))
        ci = cluster_bootstrap((d1 - d0)[ok], cluster[ok])
        verdetto = "le assenze entrano" if ci["ic_alto"] < 0 else "le assenze restano fuori"
        righe.append(f"| {nome} | {d0[ok].mean():.4f} | {d1[ok].mean():.4f} | "
                     f"{(d1 - d0)[ok].mean():+.4f} | [{ci['ic_basso']:+.4f}, {ci['ic_alto']:+.4f}] | {verdetto} |")
    return ("# Tiri e angoli: STAT1 con e senza assenze\n\n"
            f"Confronto annidato sulle stesse {len(m)} righe-squadra (Serie A "
            f"{', '.join(config.TEST_SEASONS)}), differenza = con assenze - senza "
            "(negativa = le assenze aiutano), bootstrap a cluster sulla giornata.\n\n"
            + "\n".join(righe) + "\n")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    ap.add_argument("--assenti", action="store_true",
                    help="variante con le assenze, confrontata con la run base gia' salvata")
    args = ap.parse_args()
    proteggi_produzione()
    if args.assenti:
        base = pd.read_parquet(percorso("statistiche_wf.parquet"))
        var = walk_forward(dataset(), con_assenti=True)
        var.to_parquet(percorso("statistiche_wf_assenti.parquet"), index=False)
        testo = riassunto_assenti(base, var)
        percorso("riassunto_statistiche_assenti.md").write_text(testo, encoding="utf-8")
        print(testo)
        return
    res = walk_forward(dataset())
    res.to_parquet(percorso("statistiche_wf.parquet"), index=False)
    testo = riassunto(res)
    percorso("riassunto_statistiche.md").write_text(testo, encoding="utf-8")
    print(testo)


if __name__ == "__main__":
    main()
