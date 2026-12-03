"""
Postgres spento in modalita' `doppio`: niente si scrive, ne' su file ne' nel DB.

E' successo dal 27 novembre al 2 dicembre 2026: il container era fermo,
`doppio` scriveva il CSV e l'errore del database finiva solo nel log. Sei
previsioni pre-gara sono rimaste fuori da Postgres per sempre, perche' il
database rifiuta una previsione col calcio d'inizio passato e l'import dello
storico e' chiuso. Questi test non hanno bisogno di un database: lo vogliono
irraggiungibile, su una porta dove nessuno ascolta.
"""

from __future__ import annotations

import pandas as pd
import pytest

from goalmodel import pg, registro, storage
from goalmodel.prediction import predict as predict_mod


@pytest.fixture
def db_spento(monkeypatch):
    monkeypatch.setenv(storage.VARIABILE, "doppio")
    monkeypatch.setenv(pg.VARIABILE_URL, "postgresql://nessuno:x@127.0.0.1:1/nessuno")


def _preds() -> pd.DataFrame:
    ko = pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=2)
    return pd.DataFrame([{
        "league": "ITA-Serie A", "season": "2627", "matchday": 14, "date": ko,
        "home_team": "Napoli", "away_team": "Lecce", "kickoff": ko,
        "lambda_home": 1.6, "lambda_away": 0.9, "p_home": 0.6, "p_draw": 0.22,
        "p_away": 0.18, "p_over25": 0.5, "p_btts": 0.5,
        "odds_home": 1.6, "odds_draw": 3.8, "odds_away": 5.5, "odds_source": "B365-fixtures",
    }])


def test_il_controllo_preventivo_si_ferma(db_spento) -> None:
    with pytest.raises(registro.DatabaseIrraggiungibile, match="docker compose up -d db"):
        registro.controlla_database()


def test_in_parquet_il_database_non_si_guarda(db_spento, monkeypatch) -> None:
    monkeypatch.setenv(storage.VARIABILE, "parquet")
    registro.controlla_database()


def test_append_log_non_scrive_il_file_se_il_db_e_giu(db_spento, tmp_path, monkeypatch) -> None:
    log = tmp_path / "predictions_log.csv"
    monkeypatch.setattr(predict_mod, "PREDICTIONS_LOG", log)
    with pytest.raises(registro.DatabaseIrraggiungibile):
        predict_mod.append_log(_preds(), "M1 test", pd.Timestamp.now(tz="UTC"), path=log)
    assert not log.exists(), "una previsione solo su file non entrerebbe piu' nel database"


def test_la_giornata_non_si_chiude_solo_su_file(db_spento, tmp_path) -> None:
    d = pd.DataFrame([{c: None for c in registro.COLONNE_GIORNATA}])
    with pytest.raises(registro.DatabaseIrraggiungibile):
        registro.archivia_giornata(d, "2627", 14, tmp_path)
    assert not list(tmp_path.iterdir()), "in doppio lo stato CHIUSA e' il file: non va scritto"
