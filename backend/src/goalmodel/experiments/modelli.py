"""
Modelli sperimentali: M5 che dichiara i propri set, e la media su piu' semi.

NESSUNA MODIFICA A `models/gbm.py`. `report.py` — produzione — costruisce M4
da quel modulo, e ogni ritocco alle sue classi o costanti cambierebbe il
report senza che nessuno lo decida. Qui si SOTTOCLASSA: la logica di
addestramento e previsione resta quella di `MarketAnchoredGBM`, verificata e
misurata, e cambia solo come si sceglie l'elenco di colonne.

M5Set
    M5 ancorato al mercato che dichiara i set: `M5Set(sets=["BASE"])`. Traduce
    i set nell'argomento `escludi` che la classe madre gia' capisce, al
    momento del fit — cosi' una colonna non registrata resta fuori per
    default invece di entrare di straforo.

M5MediaSemi
    Cinque M5Set identici tranne il seme, con la previsione MEDIATA in scala
    logaritmica. Non aggiunge informazione e quindi NON e' un test di
    ipotesi: riduce la varianza dovuta al campionamento di righe e colonne
    (`subsample` e `colsample_bytree` a 0.6), che su un effetto di 0.0003 RPS
    puo' decidere da che parte dello zero cade l'intervallo.

PERCHE' LA MEDIA E' SUI LOG-LAMBDA E NON SULLE PROBABILITA'
Ogni M5 produce `lambda = exp(log(lambda_mercato) + somma_alberi)`. Mediare
gli esponenti — cioe' la media geometrica dei lambda — equivale a mediare gli
alberi, e mantiene il modello dentro la famiglia Poisson a due gol: la
matrice dei risultati si ricostruisce dai lambda mediati, e 1X2, over/under e
punteggi esatti restano coerenti fra loro per costruzione. Mediare le
probabilita' 1X2 darebbe un'altra cosa: un miscuglio di cinque matrici che
non corrisponde a nessuna coppia di lambda.

Proprieta' usata dall'analisi: la media dei semi si puo' ricostruire ESATTA a
posteriori dalle previsioni dei singoli semi. `media_log_lambda` e' la stessa
funzione in entrambi i casi, e `tests/test_experiments_modelli.py` verifica
che le due strade diano gli stessi numeri.
"""

from __future__ import annotations

import pandas as pd

from .. import config
from ..models.ancorati import M5MediaSemi, M5Set, media_log_lambda
from ..models.gbm import MarketAnchoredGBM, form_features

# M5Set, M5MediaSemi e media_log_lambda vivono in `models/ancorati.py` dal
# 27/11/2026 (servono alla registrazione in parallelo); reimportati qui perche'
# esperimenti e test continuino a trovarli dove li hanno sempre cercati.
__all__ = ["M5Colonne", "M5MediaSemi", "M5Set", "media_log_lambda"]


class M5Colonne(MarketAnchoredGBM):
    """
    M5 con un elenco ESPLICITO di colonne, per le rappresentazioni derivate.

    Serve quando le colonne non esistono nel dataset ma vengono costruite dentro
    l'esperimento — le componenti principali di un blocco di BASE, per esempio.
    Il registro dei set non le conosce, e `escludi_per` le escluderebbe tutte:
    e' il comportamento giusto per il codice normale, sbagliato qui. Se una
    rappresentazione si dimostra utile, diventa un set registrato; finche' e'
    un'esplorazione, l'elenco esplicito sta nel codice dell'esperimento, dove
    si legge.
    """

    def __init__(self, colonne, seed: int = 0, etichetta: str = "colonne",
                 **params) -> None:
        parametri = {**config.GBM_PARAMS_ANCHORED, **params}
        super().__init__(escludi=(), seed=seed, **parametri)
        self.colonne = tuple(colonne)
        self.suffisso = f" [{etichetta}] s{seed}"

    def fit(self, train: pd.DataFrame) -> M5Colonne:
        assenti = [c for c in self.colonne if c not in train.columns]
        if assenti:
            raise KeyError(f"colonne dichiarate assenti dal training: {assenti[:5]}")
        tenute = set(self.colonne)
        candidate = form_features(train, escludi=())
        self.escludi = tuple(c for c in candidate if c not in tenute)
        return super().fit(train)
