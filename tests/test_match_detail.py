"""
The match page (`backend/api/match_detail.py`, `GET /api/match/...`).

What would go wrong in silence, and is therefore checked here:
  * the paywall: the page is public, and a careless route would hand the
    probabilities of an unplayed match to anyone who knows the URL;
  * the form window seeing the match itself, or the home side's away games
    in the "at venue" window;
  * "nobody missing" and "never downloaded" collapsing into the same empty list;
  * the exact scores not adding up to the 1X2 the round page shows.

Synthetic frames throughout: no data folder needed, so it runs in CI.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend.api import app, match_detail, store

SEASON = "2026-27"


def _master() -> pd.DataFrame:
    """Napoli's last games: two at home, two away, one on the match day itself."""
    rows = [
        # date, home, away, FTHG, FTAG, HS, AS, HC, AC
        ("2026-11-01", "Napoli", "Roma", 2, 0, 15, 8, 6, 2),
        ("2026-11-08", "Lazio", "Napoli", 1, 1, 10, 12, 4, 5),
        ("2026-11-15", "Napoli", "Inter", 0, 3, 9, 14, 3, 7),
        ("2026-11-22", "Genoa", "Napoli", 0, 2, 7, 16, 2, 8),
        # Same day as the match under test: must never enter its form.
        ("2026-11-29", "Napoli", "Milan", 5, 0, 30, 1, 12, 0),
    ]
    df = pd.DataFrame(rows, columns=["date", "home_team", "away_team", "FTHG", "FTAG",
                                     "HS", "AS", "HC", "AC"])
    df["date"] = pd.to_datetime(df["date"])
    df["league"] = "ITA-Serie A"
    df["season"] = "2627"
    for c in ("HST", "AST", "home_xg", "away_xg", "home_ppda", "away_ppda"):
        df[c] = np.nan
    return df


def test_form_stops_before_the_match_day_and_splits_by_venue() -> None:
    long = match_detail._long(_master())
    form = match_detail.team_form(long, "Napoli", pd.Timestamp("2026-11-29"), "A")

    overall = form["overall"]
    assert overall["n"] == 4, "the match on the same day leaked into the form"
    assert [m["opponent"] for m in overall["matches"]] == ["Roma", "Lazio", "Inter", "Genoa"]
    assert overall["points"] == 3 + 1 + 0 + 3
    assert overall["averages"]["corners_for"] == pytest.approx((6 + 5 + 3 + 8) / 4)
    assert overall["averages"]["shots_against"] == pytest.approx((8 + 10 + 14 + 7) / 4)
    # A stat the source does not have is null, not zero.
    assert overall["averages"]["xg_for"] is None

    away = form["at_venue"]
    assert [m["venue"] for m in away["matches"]] == ["A", "A"]
    assert [m["opponent"] for m in away["matches"]] == ["Lazio", "Genoa"]


def test_nobody_missing_is_not_the_same_as_no_data() -> None:
    snap = pd.DataFrame({
        "season": ["2627", "2627", "2627"],
        "home_team": ["Sassuolo", "Sassuolo", "Inter"],
        "away_team": ["Napoli", "Napoli", "Genoa"],
        "team": ["Napoli", "Sassuolo", None],
        "player": ["Anguissa", "Berardi", None],
        "reason": ["injured", "injured doubtful", None],
        "downloaded_at": pd.Timestamp("2026-11-27 14:00", tz="UTC"),
    })
    sas = match_detail._absentees(snap, "2627", "Sassuolo", "Napoli")
    assert sas["available"] and [a["player"] for a in sas["away"]] == ["Anguissa"]
    assert sas["home"][0]["doubtful"] and sas["home"][0]["reason_label"] == "in dubbio"

    inter = match_detail._absentees(snap, "2627", "Inter", "Genoa")
    assert inter["available"] is True, "a match looked at with nobody missing"
    assert inter["home"] == [] and inter["away"] == []

    other = match_detail._absentees(snap, "2627", "Roma", "Monza")
    assert other["available"] is False, "a match the snapshot never covered"
    assert match_detail._absentees(None, "2627", "Roma", "Monza")["available"] is False


def test_the_distribution_adds_up_to_the_1x2() -> None:
    from goalmodel.models.baseline import all_markets

    lam_h, lam_a = 1.09, 2.05
    d = match_detail.distribution(lam_h, lam_a)
    assert sum(t["p"] for t in d["total_goals"]) == pytest.approx(1.0, abs=1e-9)
    ps = [s["p"] for s in d["scores"]]
    assert ps == sorted(ps, reverse=True)

    # The full matrix, summed by sign, is the 1X2 of the registry's markets.
    from goalmodel.models.baseline import score_matrix
    mat = score_matrix(np.array([lam_h]), np.array([lam_a]), rho=d["rho"])[0]
    i = np.arange(mat.shape[0])
    p_away = float((mat * (i[:, None] < i[None, :])).sum())
    assert p_away == pytest.approx(float(all_markets(np.array([lam_h]), np.array([lam_a]))["2"].iloc[0]))


# --- the route and the paywall ----------------------------------------------

def _record(**over) -> dict:
    base = dict(season=SEASON, matchday=13, kickoff_utc="2026-11-29T17:00:00Z",
                match_date="2026-11-29T00:00:00Z", home_team="Sassuolo",
                away_team="Napoli", status=store.STATUS_PREDICTED, valid=True,
                p_home=0.196, p_draw=0.210, p_away=0.594, p_over25=0.55, p_btts=0.5,
                lambda_home=1.09, lambda_away=2.05, goals_home=None, goals_away=None)
    base.update(over)
    return base


@pytest.fixture
def fake_data(monkeypatch):
    long = match_detail._long(_master())
    monkeypatch.setattr(match_detail, "_long_cached", lambda *a, **k: long)
    monkeypatch.setattr(store, "read_missing_round", lambda *a, **k: None)
    monkeypatch.setattr(store, "read_stat_predictions", lambda *a, **k: pd.DataFrame({
        "season": ["2627"], "home_team": ["Sassuolo"], "away_team": ["Napoli"],
        "home_shots": [9.5], "away_shots": [14.2], "home_shots_on_target": [3.1],
        "away_shots_on_target": [5.0], "home_corners": [4.0], "away_corners": [5.5],
    }))
    monkeypatch.setattr(store, "has_season", lambda *a, **k: True)
    monkeypatch.setattr(store, "round_matches", lambda *a, **k: [_record()])


def _as(user) -> TestClient:
    from backend.auth.deps import viewer
    app.dependency_overrides[viewer] = lambda: user
    return TestClient(app)


def _subscriber():
    import datetime as dt
    import uuid

    from backend.auth.access import Principal
    return Principal(user_id=uuid.uuid4(), session_id=uuid.uuid4(),
                     permissions=frozenset({"data:read", "picks:read"}),
                     expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=15))


URL = f"/api/match/{SEASON}/13/Sassuolo/Napoli"


def test_an_anonymous_caller_gets_the_facts_and_not_the_prediction(fake_data) -> None:
    try:
        r = _as(None).get(URL)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    body = r.json()
    assert body["prediction"] is None
    for field in ("p_home", "p_draw", "p_away", "lambda_home", "lambda_away", "p_over25"):
        assert body["match"][field] is None, f"{field} reached an anonymous caller"
    assert body["form_away"]["overall"]["n"] == 4, "the facts are public"
    assert body["absentees"]["available"] is False


def test_a_subscriber_gets_the_prediction_unfolded(fake_data) -> None:
    try:
        r = _as(_subscriber()).get(URL)
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 200
    body = r.json()
    assert body["match"]["p_away"] == pytest.approx(0.594)
    assert body["prediction"] is not None and len(body["prediction"]["scores"]) == 8


def test_an_unknown_match_is_404(fake_data) -> None:
    try:
        r = _as(_subscriber()).get(f"/api/match/{SEASON}/13/Roma/Monza")
    finally:
        app.dependency_overrides.clear()
    assert r.status_code == 404


def test_shots_and_corners_come_from_the_model_only_where_it_won(fake_data, monkeypatch) -> None:
    """
    STAT1 is model output: shown only for statistics in `VALIDATE` and only to
    who may see the prediction. Everyone else, and every other statistic,
    gets the last-5 average, labelled as such.
    """
    from goalmodel.models import statistiche
    monkeypatch.setattr(statistiche, "VALIDATE", ("corners",))

    try:
        sub = {r["stat"]: r for r in _as(_subscriber()).get(URL).json()["team_stats"]}
        anon = {r["stat"]: r for r in _as(None).get(URL).json()["team_stats"]}
    finally:
        app.dependency_overrides.clear()

    assert sub["corners"] == {"stat": "corners", "home": 4.0, "away": 5.5, "source": "model"}
    assert sub["shots"]["source"] == "average", "a statistic that did not win stays an average"
    assert all(r["source"] == "average" for r in anon.values()),         "model output reached an anonymous caller for an unplayed match"
    # The average is Napoli's own corners over its last four (synthetic) games.
    assert anon["corners"]["away"] == pytest.approx((6 + 5 + 3 + 8) / 4)
