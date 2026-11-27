"""
Medie mobili degli angoli, per il modello di tiri e angoli (`models/statistiche.py`).

PERCHE' UN MODULO A PARTE E NON UNA RIGA IN `form.STATS`. Le feature di forma
sono il set BASE, congelato (`features/sets.py`): aggiungervi una statistica
cambierebbe le colonne che M4 e M5 vedono, cioe' due modelli gia' misurati.
Qui si riusano le stesse funzioni (`league_means`, `ewma_by_team`, `to_wide`)
con la stessa half-life e la stessa attenuazione di fine stagione, su un
formato lungo che contiene solo gli angoli. Stessa garanzia anti-leakage:
ogni riga riceve lo stato PRIMA della partita.

Non scrive niente: costa pochi secondi e si calcola dove serve.
"""

from __future__ import annotations

import logging

import pandas as pd

from .. import config
from . import form

log = logging.getLogger("corners")

KEYS = config.JOIN_KEYS
COLONNE = ("HC", "AC")


def to_long(df: pd.DataFrame) -> pd.DataFrame:
    """Due righe per partita, `corners_for` e `corners_against` dal lato della squadra."""
    frames = []
    for venue, (own, opp) in (("home", COLONNE), ("away", COLONNE[::-1])):
        frames.append(pd.DataFrame({
            "league": df["league"].values,
            "season": df["season"].values,
            "date": pd.to_datetime(df["date"]).values,
            "team": df[f"{venue}_team"].values,
            "venue": venue,
            "home_team": df["home_team"].values,
            "away_team": df["away_team"].values,
            "corners_for": pd.to_numeric(df[own], errors="coerce").values,
            "corners_against": pd.to_numeric(df[opp], errors="coerce").values,
        }))
    long = pd.concat(frames, ignore_index=True)
    return long.sort_values(["team", "date"]).reset_index(drop=True)


def build(df: pd.DataFrame) -> pd.DataFrame:
    """
    `home/away/diff_corners_for_ewm` e `..._against_ewm`, una riga per partita.

    `df` puo' contenere righe future con HC/AC nulli: ricevono lo stato dopo
    l'ultima partita giocata, come in `form.build`.
    """
    long = to_long(df)
    value_cols = ["corners_for", "corners_against"]
    means = form.league_means(long, value_cols)
    stato = form.ewma_by_team(long, value_cols, means,
                              halflife=config.FORM_HALFLIFE,
                              regression=config.SEASON_REGRESSION)
    wide = form.to_wide(long, stato, value_cols)
    tenere = KEYS + [c for c in wide.columns if "corners" in c]
    return wide[tenere]
