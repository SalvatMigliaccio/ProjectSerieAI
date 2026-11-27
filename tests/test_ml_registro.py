"""
M5's official series: the API reads it from the registry, not from the CSV.

From 27/11/2026 `goalmodel.prediction.ai` writes M5 to the predictions log
next to M1. Two things would break in silence:
  * the API looking for a `model_version` the pipeline does not write (the
    name is copied, not imported, to keep LightGBM out of the API);
  * the legacy CSV shadowing the registry for a matchday that has both.
"""

from __future__ import annotations

import pandas as pd
from backend.api import ml, store

from goalmodel import config

COLS = ["timestamp_prediction", "model_version", "league", "season", "matchday",
        "match_date", "home_team", "away_team", "lambda_home", "lambda_away",
        "p_home", "p_draw", "p_away", "p_over25", "p_btts", "odds_home",
        "odds_draw", "odds_away", "odds_source"]


def test_the_api_looks_for_the_name_the_pipeline_writes() -> None:
    from goalmodel.prediction import ai
    assert ml.AI_MODEL == ai.MODEL_VERSION


def _row(model: str, lh: float, la: float) -> dict:
    return dict(timestamp_prediction="2026-12-04T15:00:00+00:00", model_version=model,
                league="ITA-Serie A", season="2627", matchday=14,
                match_date="2026-12-06T00:00:00", home_team="Napoli", away_team="Roma",
                lambda_home=lh, lambda_away=la, p_home=0.5, p_draw=0.25, p_away=0.25,
                p_over25=0.5, p_btts=0.5, odds_home=1.9, odds_draw=3.4, odds_away=4.2,
                odds_source="B365-fixtures")


def test_the_ai_series_comes_only_from_the_registry(tmp_path) -> None:
    """
    The old CSVs hold M5, the anchored model; the AI model is now M4 free of
    the market. A matchday with only a CSV must NOT show up as the AI's.
    """
    track = tmp_path / "track_record"
    (track / "rounds").mkdir(parents=True)
    pd.DataFrame([_row(store.PRODUCTION_MODEL, 1.60, 1.10),
                  _row(ml.AI_MODEL, 1.70, 1.05)], columns=COLS).to_csv(
        track / "predictions_log.csv", index=False)
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    pd.DataFrame({"home_team": ["Inter"], "away_team": ["Milan"], "lam casa M5": [9.0],
                  "lam fuori M5": [9.0], "lam casa mkt": [9.0], "lam fuori mkt": [9.0],
                  "timestamp_prediction": ["2026-12-04T10:00:00+00:00"]}).to_csv(
        legacy / "previsioni_m5_2627_13.csv", index=False)
    src = store.Sources(**{**store.Sources.at(track, config.DATA).__dict__,
                           "ml_predictions": legacy})

    df, certified = ml._frame("2026-27", 14, src)
    assert certified is True
    row = df.iloc[0]
    assert (row["lam casa M5"], row["lam fuori M5"]) == (1.70, 1.05), "AI from its own row"
    assert (row["lam casa mkt"], row["lam fuori mkt"]) == (1.60, 1.10), "market from M1's row"
    assert ml.available("2026-27", src) == [14], "the legacy CSV of matchday 13 is not served"
