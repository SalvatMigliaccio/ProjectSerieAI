"""
Il giorno della partita (`prediction/giorno_partita.py`).

Le tre cose che, sbagliate, non darebbero errore ma falserebbero il test
pre-registrato sul blocco giocatori:
  * una riga "nessun assente" contata come un assente senza nome;
  * uno snapshot vecchio (quello del venerdi', liste ancora vuote) usato come
    se fosse fresco;
  * due versioni registrate con lo stesso `model_version`, che il registro
    deduplicherebbe in silenzio tenendone una sola.
Dati sintetici: niente cartella dati, gira in CI.
"""

from __future__ import annotations

import pandas as pd

from goalmodel import storage
from goalmodel.features import players
from goalmodel.prediction import giorno_partita as gp

ADESSO = pd.Timestamp("2026-11-29 08:00", tz="UTC")


def _snap(scaricato: pd.Timestamp) -> pd.DataFrame:
    return pd.DataFrame({
        "league": "ITA-Serie A", "season": "2627",
        "home_team": ["Sassuolo", "Sassuolo", "Roma"],
        "away_team": ["Napoli", "Napoli", "Monza"],
        "team": ["Napoli", "Sassuolo", None],
        "player": ["Anguissa", "Berardi", None],
        "reason": ["injured", "injured doubtful", None],
        "downloaded_at": scaricato,
    })


def test_nobody_missing_marks_the_match_covered_but_adds_no_absentee() -> None:
    out = players.assenze_da_snapshot(_snap(ADESSO))
    roma = out[out["home_team"] == "Roma"]
    assert len(roma) == 1, "the empty-list row must stay: it marks the match as covered"
    assert not roma["indisponibile"].any(), "a null player is not an absentee"
    sas = out[out["home_team"] == "Sassuolo"].set_index("player")["indisponibile"]
    assert sas["Anguissa"] and not sas["Berardi"], "doubtful players are not unavailable"


def _fixtures() -> pd.DataFrame:
    return pd.DataFrame({
        "league": "ITA-Serie A", "season": "2627",
        "home_team": ["Sassuolo", "Roma", "Lecce"],
        "away_team": ["Napoli", "Monza", "Atalanta"],
        "kickoff": ADESSO + pd.Timedelta(hours=9),
    })


def test_a_stale_snapshot_is_not_used(monkeypatch) -> None:
    vecchio = _snap(ADESSO - pd.Timedelta(days=2))
    monkeypatch.setattr(storage, "leggi_opzionale", lambda *a, **k: vecchio)
    coperte, snap = gp.coperte_dallo_snapshot(_fixtures(), ADESSO)
    assert coperte.empty and snap is None


def test_only_covered_matches_are_predicted(monkeypatch) -> None:
    fresco = _snap(ADESSO - pd.Timedelta(minutes=20))
    monkeypatch.setattr(storage, "leggi_opzionale", lambda *a, **k: fresco)
    coperte, snap = gp.coperte_dallo_snapshot(_fixtures(), ADESSO)
    assert set(coperte["home_team"]) == {"Sassuolo", "Roma"}, "Lecce is not in the snapshot"
    assert snap is not None


def test_the_three_versions_have_distinct_names_and_the_right_spec() -> None:
    versioni = gp.modelli()
    nomi = [m.name for m in versioni]
    assert len(set(nomi)) == 3, f"same model_version would be deduplicated: {nomi}"
    assert all(n.endswith(gp.SUFFISSO) for n in nomi)
    simmetrico = versioni[2]
    assert simmetrico.sets == ("BASE", "GIOCATORI")
    assert all(m.togli == gp.SIMMETRICO for m in simmetrico.modelli)
    assert versioni[0].sets == ("BASE",)
