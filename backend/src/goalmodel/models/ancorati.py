"""
M5 ancorato al mercato con set dichiarati, e la media su piu' semi.

SPOSTATI QUI DA `experiments/modelli.py` IL 27 NOVEMBRE 2026, COPIATI ALLA
LETTERA. Il motivo e' uno solo: `prediction/giorno_partita.py` registra in
PARALLELO nel registro le ipotesi pre-registrate sul blocco giocatori (M5 con e
senza le assenze), e la produzione non puo' importare `experiments`. Non e' una
promozione: M1 resta il modello principale, e queste versioni hanno il loro
`model_version`, come M1 con rho=-0.16. `experiments/modelli.py` le reimporta
da qui, quindi gli esperimenti e i loro test non cambiano.

Per il razionale di M5Set e M5MediaSemi (perche' i set al momento del fit,
perche' la media sui log-lambda) vedi la docstring di `experiments/modelli.py`.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import config
from ..features import sets as sets_mod
from .baseline import PRED_COLS, Model, predictions_from_lambdas
from .gbm import MarketAnchoredGBM, form_features


class M5Set(MarketAnchoredGBM):
    """M5 ancorato al mercato, con le colonne scelte per set dichiarati."""

    def __init__(self, sets, seed: int = 0, togli: tuple[str, ...] = (),
                 etichetta: str | None = None, **params) -> None:
        parametri = {**config.GBM_PARAMS_ANCHORED, **params}
        super().__init__(escludi=(), seed=seed, **parametri)
        self.sets = tuple(sets)
        # Colonne da togliere DENTRO i set dichiarati: serve alle verifiche di
        # robustezza, dove si vuole un set meno qualcosa, non un set nuovo.
        self.togli = tuple(togli)
        nome = etichetta or "+".join(self.sets)
        self.suffisso = f" [{nome}] s{seed}"

    def fit(self, train: pd.DataFrame) -> M5Set:
        dichiarate = set(sets_mod.colonne(self.sets))
        estranee = [c for c in self.togli if c not in dichiarate]
        if estranee:
            raise ValueError(f"togli contiene colonne fuori dai set {self.sets}: {estranee}")

        candidate = form_features(train, escludi=())
        self.escludi = tuple(sorted(
            set(sets_mod.escludi_per(candidate, self.sets)) | set(self.togli)
        ))
        return super().fit(train)


def media_log_lambda(previsioni: list[pd.DataFrame], index: pd.Index,
                     rho: float = config.DC_RHO) -> pd.DataFrame:
    """
    Media geometrica dei lambda di piu' modelli, poi la matrice dei risultati.

    Una riga resta NaN se almeno un modello non l'ha prevista: mediare su un
    numero di semi diverso da riga a riga produrrebbe un modello diverso per
    ogni partita.
    """
    lh = np.vstack([np.log(p["lambda_home"].to_numpy(float)) for p in previsioni])
    la = np.vstack([np.log(p["lambda_away"].to_numpy(float)) for p in previsioni])
    mh, ma = np.exp(lh.mean(axis=0)), np.exp(la.mean(axis=0))

    out = pd.DataFrame(np.nan, index=index, columns=PRED_COLS)
    ok = np.isfinite(mh) & np.isfinite(ma)
    if ok.any():
        pieni = predictions_from_lambdas(mh[ok], ma[ok], index=index[ok], rho=rho)
        out.loc[pieni.index, PRED_COLS] = pieni
    return out


class M5MediaSemi(Model):
    """La media di piu' M5Set che differiscono solo per il seme."""

    def __init__(self, sets, semi: tuple[int, ...] = (0, 1, 2, 3, 4),
                 togli: tuple[str, ...] = (), etichetta: str | None = None) -> None:
        self.sets = tuple(sets)
        self.semi = tuple(semi)
        self.modelli = [M5Set(sets, seed=s, togli=togli, etichetta=etichetta)
                        for s in self.semi]
        nome = etichetta or "+".join(self.sets)
        self._name = f"M5 media {len(self.semi)} semi [{nome}]"

    @property
    def name(self) -> str:
        return self._name

    def fit(self, train: pd.DataFrame) -> M5MediaSemi:
        for m in self.modelli:
            m.fit(train)
        return self

    def predict(self, test: pd.DataFrame) -> pd.DataFrame:
        return media_log_lambda([m.predict(test) for m in self.modelli], test.index)
