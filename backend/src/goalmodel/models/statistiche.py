"""
Tiri, tiri in porta e angoli attesi per squadra: un modello SECONDARIO.

COSA NON E'. Non tocca M1, il registro ne' il track record: la previsione del
progetto resta i gol, e l'1X2 resta derivato da quelli. Questo modello esiste
per la pagina partita, dove prima c'erano solo medie, ed e' stato misurato
contro quelle medie prima di essere mostrato (`experiments/statistiche_wf.py`,
riassunto versionato in `experiments/output/riassunto_statistiche.md`).

FORMULAZIONE. Una riga per squadra per partita, non una per partita con due
uscite: casa e trasferta condividono la stessa relazione fra forma e
produzione, e il fattore campo entra come feature (`is_home`). Raddoppia i dati
e dimezza i modelli. Un LightGBM Poisson per statistica, perche' sono conteggi.

FEATURE, tutte note a T-24h:
  * forma della squadra e dell'avversario (medie mobili leakage-safe di
    `form.py`, piu' gli angoli di `features/corners.py`);
  * i lambda del mercato, dal lato della squadra e dell'avversario. Sono il
    riassunto piu' informato di quanto una squadra attacchera': chi e' atteso
    segnare di piu' tira di piu'.

LA BASELINE da battere e' quella che la pagina mostrava: la media fra quanto la
squadra produce e quanto l'avversario concede (`baseline`).
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import config

log = logging.getLogger("statistiche")

KEYS = config.JOIN_KEYS
MODEL_VERSION = "STAT1 LightGBM Poisson tiri/angoli"

# statistica -> (colonna casa, colonna trasferta, prefisso della forma)
TARGET: dict[str, tuple[str, str, str]] = {
    "shots": ("HS", "AS", "shots"),
    "shots_on_target": ("HST", "AST", "sot"),
    "corners": ("HC", "AC", "corners"),
}

# Le statistiche per cui il modello ha battuto le medie in walk-forward, con
# intervallo tutto sotto zero (`experiments/statistiche_wf.py`, regole scritte
# prima). Solo queste vanno in pagina come previsione; per le altre la pagina
# mostra la media. Si cambia SOLO dopo una nuova misura.
# Misura del 27/11/2026 (Serie A 2023/24-2025/26, 2280 righe-squadra, blocchi
# mensili), devianza di Poisson modello - medie, IC 95% a cluster sulla giornata:
#   tiri            -0.247 [-0.311, -0.184]   MAE 3.71 -> 3.43
#   tiri in porta   -0.112 [-0.141, -0.084]   MAE 1.73 -> 1.63
#   angoli          -0.139 [-0.177, -0.102]   MAE 2.15 -> 2.05
VALIDATE: tuple[str, ...] = ("shots", "shots_on_target", "corners")

# Le medie mobili usate, dal punto di vista della squadra ("own") e
# dell'avversario ("opp"). I nomi sono quelli di `form.py` e `corners.py`.
FORMA = ("shots", "sot", "corners", "goals", "np_xg", "ppda", "deep", "xpts")

# Le assenze (blocco GIOCATORI, `features/players.py`), per la variante
# `con_assenti`. NaN prima del 2021/22: LightGBM li gestisce nativamente.
ASSENZE = ("quota_minuti_assenti", "quota_ga_assente", "n_assenti")


def righe_squadra(df: pd.DataFrame) -> pd.DataFrame:
    """
    Dal formato partita al formato squadra: due righe per partita.

    `df` deve avere le chiavi, la data, le medie mobili `home_/away_<stat>_
    {for,against}_ewm`, `mkt_lambda_home/away` e, per le partite giocate, le
    colonne grezze dei tre conteggi.
    """
    parti = []
    for lato, altro, casa in (("home", "away", 1), ("away", "home", 0)):
        out = pd.DataFrame({k: df[k].values for k in KEYS + ["date"]})
        out["side"] = lato
        out["is_home"] = casa
        out["team"] = df[f"{lato}_team"].values
        for stat in FORMA:
            for verso in ("for", "against"):
                own, opp = f"{lato}_{stat}_{verso}_ewm", f"{altro}_{stat}_{verso}_ewm"
                out[f"own_{stat}_{verso}"] = df[own].values if own in df else np.nan
                out[f"opp_{stat}_{verso}"] = df[opp].values if opp in df else np.nan
        for a in ASSENZE:
            out[f"own_{a}"] = df[f"{lato}_{a}"].values if f"{lato}_{a}" in df else np.nan
            out[f"opp_{a}"] = df[f"{altro}_{a}"].values if f"{altro}_{a}" in df else np.nan
        out["mkt_own"] = df[f"mkt_lambda_{lato}"].values if f"mkt_lambda_{lato}" in df else np.nan
        out["mkt_opp"] = df[f"mkt_lambda_{altro}"].values if f"mkt_lambda_{altro}" in df else np.nan
        for nome, (col_h, col_a, _) in TARGET.items():
            col = col_h if lato == "home" else col_a
            out[f"y_{nome}"] = pd.to_numeric(df[col], errors="coerce").values if col in df else np.nan
        parti.append(out)
    return pd.concat(parti, ignore_index=True)


def colonne_feature(con_assenti: bool = False) -> list[str]:
    cols = ["is_home", "mkt_own", "mkt_opp"]
    for stat in FORMA:
        for verso in ("for", "against"):
            cols += [f"own_{stat}_{verso}", f"opp_{stat}_{verso}"]
    if con_assenti:
        cols += [f"{lato}_{a}" for a in ASSENZE for lato in ("own", "opp")]
    return cols


def baseline(righe: pd.DataFrame, nome: str) -> np.ndarray:
    """
    Quello che la pagina mostrava: media fra quanto la squadra produce e
    quanto l'avversario concede di quella statistica. Dove una delle due manca
    resta l'altra.
    """
    pref = TARGET[nome][2]
    a = righe[f"own_{pref}_for"].to_numpy(float)
    b = righe[f"opp_{pref}_against"].to_numpy(float)
    return np.where(np.isnan(a), b, np.where(np.isnan(b), a, (a + b) / 2))


class ModelloStatistiche:
    """
    Tre LightGBM Poisson (tiri, tiri in porta, angoli) su righe-squadra.

    Il numero di alberi lo decide l'arresto anticipato sull'ultimo 10% del
    training IN ORDINE DI DATA, come in `gbm.py`: informazione gia' nota prima
    della partita, quindi non e' leakage. Parametri fissi, non tarati: un
    modello secondario non giustifica una ricerca su griglia.
    """

    name = MODEL_VERSION

    def __init__(self, seed: int = 0, max_trees: int = 2000, con_assenti: bool = False) -> None:
        self.seed = seed
        self.con_assenti = con_assenti
        self.max_trees = max_trees
        self.modelli: dict[str, object] = {}
        self.alberi: dict[str, int] = {}

    def _params(self, n: int) -> dict:
        return dict(objective="poisson", n_estimators=n, learning_rate=0.03,
                    num_leaves=15, min_child_samples=100, subsample=0.8,
                    subsample_freq=1, colsample_bytree=0.8, reg_lambda=1.0,
                    random_state=self.seed, n_jobs=1, verbose=-1)

    def fit(self, righe: pd.DataFrame) -> ModelloStatistiche:
        from lightgbm import LGBMRegressor, early_stopping, log_evaluation

        righe = righe.sort_values("date", kind="stable")
        x_all = righe[colonne_feature(self.con_assenti)]
        for nome in TARGET:
            y = righe[f"y_{nome}"].to_numpy(float)
            ok = ~np.isnan(y)
            x, y = x_all[ok], y[ok]
            n_head = int(len(x) * 0.9)
            probe = LGBMRegressor(**self._params(self.max_trees))
            probe.fit(x.iloc[:n_head], y[:n_head],
                      eval_X=x.iloc[n_head:], eval_y=y[n_head:], eval_metric="poisson",
                      callbacks=[early_stopping(100, verbose=False), log_evaluation(0)])
            best = int(probe.best_iteration_ or self.max_trees)
            self.alberi[nome] = best
            self.modelli[nome] = LGBMRegressor(**self._params(best)).fit(x, y)
        return self

    def predict(self, righe: pd.DataFrame) -> pd.DataFrame:
        x = righe[colonne_feature(self.con_assenti)]
        out = righe[KEYS + ["side"]].copy()
        for nome, modello in self.modelli.items():
            out[nome] = modello.predict(x)
        return out


def poisson_deviance(y: np.ndarray, mu: np.ndarray) -> np.ndarray:
    """Devianza di Poisson per osservazione: la metrica naturale per un conteggio."""
    mu = np.clip(mu, 1e-9, None)
    with np.errstate(divide="ignore", invalid="ignore"):
        term = np.where(y > 0, y * np.log(y / mu), 0.0)
    return 2 * (term - (y - mu))
