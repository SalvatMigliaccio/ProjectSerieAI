"""
The API: every endpoint, the required fields, and the null contract.

WHAT THIS TEST IS REALLY FOR. Three of these checks cover failures that would
not raise anywhere else:

  - a null turned into a zero. `rps: 0.0` is a perfect prediction, and a
    frontend would draw a triumph where there is no data. Asserted with
    `is None`, never `== 0`, or the test would pass on the bug it exists for.
  - a write route sneaking in. The track record is only valid because it is
    written before kickoff by a local process; an HTTP write endpoint is
    exactly how that guarantee is lost.
  - a model getting loaded. The API must never run LightGBM. The invariant is
    structural: after importing the app, `lightgbm` must be absent from
    `sys.modules`.

The unplayed-match case does not exist in the real track record yet — every
logged match has been played — so it is built here on a COPY of the track
record in a temporary directory. Nothing in this file writes to the real one.

Usage:
    python -m tests.test_api
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from backend.api import app, store
from fastapi.testclient import TestClient

from goalmodel import config

client = TestClient(app)


@pytest.fixture(autouse=True)
def _signed_in():
    """
    Every test in this file calls the API as a signed-in user.

    WHY AN OVERRIDE RATHER THAN A REAL SIGN-IN. These tests are about payload
    shapes, caching and the read-only guarantees — not about authentication,
    which has its own files. Making each one create an account and verify an
    email would need Postgres for tests that otherwise touch only parquet and
    CSV, and would couple this file to a flow it is not checking.

    `current_principal` is the seam: since ADR 0003 the caller is the access
    token, and `require_permission` reads the permissions it carries.
    Replacing it grants the request whatever this stub says it holds. The
    permission names are the real ones, so a route asking for a permission
    that does not exist here still fails.
    """
    import datetime as dt
    import uuid

    from backend.auth.access import Principal
    from backend.auth.deps import current_principal, viewer

    stub = Principal(
        user_id=uuid.uuid4(), session_id=uuid.uuid4(),
        permissions=frozenset({"data:read", "picks:read", "users:manage", "system:manage"}),
        expires_at=dt.datetime.now(dt.UTC) + dt.timedelta(minutes=15),
    )

    # BOTH SEAMS, because there are two. `current_principal` is the one
    # `require_permission` uses to refuse; `viewer` is the one the public
    # routes use to decide how much to show. Overriding only the first leaves
    # every free-tier route treating these tests as anonymous, which shows up
    # as matches quietly missing from a payload rather than as a 401.
    app.dependency_overrides[current_principal] = lambda: stub
    app.dependency_overrides[viewer] = lambda: stub
    try:
        yield stub
    finally:
        app.dependency_overrides.pop(current_principal, None)
        app.dependency_overrides.pop(viewer, None)

SEASON = "2026-27"

REQUIRED_MATCH_FIELDS = [
    "season", "matchday", "kickoff_utc", "home_team", "away_team", "status",
    "p_home", "p_draw", "p_away", "p_over25", "p_btts",
    "lambda_home", "lambda_away", "predicted_outcome",
    "odds_home", "odds_draw", "odds_away", "odds_source",
    "fair_odds_home", "fair_odds_draw", "fair_odds_away", "overround",
    "goals_home", "goals_away", "actual_outcome", "correct", "rps",
    "valid", "invalid_reason", "timestamp_prediction", "model_version",
]

REQUIRED_SEASON_FIELDS = [
    "season", "model_version", "matches_predicted", "matches_resolved",
    "rps_production", "rps_backtest_reference", "hits", "hits_denominator",
    "hit_rate", "sample_significant", "significance",
]

REQUIRED_SELECTION_FIELDS = [
    "matchday", "kickoff_utc", "home_team", "away_team", "market", "market_label",
    "probability", "fair_odds", "book_odds", "status", "valid",
    "goals_home", "goals_away", "won",
]

FORBIDDEN_FIELDS = ["expected_value", "ev", "stake", "bet", "edge", "value"]


def test_every_endpoint_answers() -> None:
    for url in ("/api/health", "/api/status", f"/api/season/{SEASON}",
                f"/api/rounds/{SEASON}", f"/api/rounds/{SEASON}/3",
                f"/api/matches/{SEASON}", f"/api/track-record/{SEASON}"):
        assert client.get(url).status_code == 200, url


def test_season_accepts_both_forms() -> None:
    long_form = client.get(f"/api/season/{SEASON}").json()
    short_form = client.get("/api/season/2627").json()
    assert long_form == short_form
    assert long_form["season"] == SEASON, "the public form is always 2026-27"


def test_match_fields_present() -> None:
    matches = client.get(f"/api/matches/{SEASON}").json()
    assert matches, "no matches in the track record"
    for field in REQUIRED_MATCH_FIELDS:
        assert field in matches[0], f"missing field: {field}"


def test_no_betting_advice_exposed() -> None:
    """Fair odds and overround are descriptive; EV and stakes are not exposed."""
    payload = json.dumps(client.get(f"/api/matches/{SEASON}").json()).lower()
    for field in FORBIDDEN_FIELDS:
        assert f'"{field}"' not in payload, f"the API must not expose {field}"


def test_invalid_row_keeps_result_but_not_metrics() -> None:
    """A row written after kickoff: result yes, metrics null, reason given."""
    invalid = client.get(f"/api/matches/{SEASON}?status=invalid").json()
    assert invalid, "the track record has two rows written after kickoff"
    for match in invalid:
        assert match["rps"] is None
        assert match["correct"] is None
        assert match["valid"] is False
        assert match["invalid_reason"]
        assert match["goals_home"] is not None, "the result is known and must show"


def test_unplayed_match_is_null_not_zero() -> None:
    """On a copy of the track record, with one match that has not been played."""
    with tempfile.TemporaryDirectory() as tmp:
        track = Path(tmp) / "track_record"
        shutil.copytree(config.TRACK_RECORD, track)

        log_path = track / "predictions_log.csv"
        log = pd.read_csv(log_path)
        # UNA RIGA DEL MODELLO DI PRODUZIONE, non l'ultima del file. Da quando
        # predict_round scrive anche il modello in parallelo (rho=-0.16) dopo
        # ogni riga principale, l'ultima riga e' quella parallela: l'API la
        # filtra, e la partita finta spariva. Il test si e' rotto il giorno in
        # cui il registro ha avuto la prima giornata scritta dopo l'aggiunta.
        future = log[log["model_version"] == store.PRODUCTION_MODEL].iloc[-1].copy()
        # SQUADRE INVENTATE, non una coppia vera. Il test usava Monza-Sassuolo
        # contando che non fosse giocata: da quando l'API cerca il risultato
        # nella catena delle fonti lo trovava — la partita si e' giocata davvero
        # — e il test misurava i dati, non il codice. Una coppia vera prima o
        # poi si gioca sempre; questa no.
        future["home_team"], future["away_team"] = "Squadra Casa", "Squadra Fuori"
        future["matchday"] = 5
        future["match_date"] = "2026-09-18"
        pd.concat([log, future.to_frame().T], ignore_index=True).to_csv(
            log_path, index=False)

        sources = store.Sources.at(track, config.DATA)
        matches = store.matches(SEASON, src=sources)
        pending = [m for m in matches if m["home_team"] == "Squadra Casa"]
        assert len(pending) == 1

        match = pending[0]
        assert match["status"] == store.STATUS_PREDICTED
        assert match["rps"] is None
        assert match["correct"] is None
        assert match["goals_home"] is None
        assert match["actual_outcome"] is None
        assert match["valid"] is True
        assert match["p_home"] is not None, "the prediction itself must be there"


def test_played_but_not_closed_shows_a_provisional_result() -> None:
    """
    A score found by the results chain makes a match `played`, never `resolved`.

    The difference is the whole point: `resolved` feeds RPS and hits, and those
    may come only from the archive `close_round` writes. A provisional score in
    the metrics would let a 2-1 "on the pitch" count before football-data
    publishes an official 0-3.
    """
    row = {
        "season": "2627", "matchday": 6, "match_date": pd.Timestamp("2026-10-10"),
        "home_team": "Squadra Casa", "away_team": "Squadra Fuori",
        "p_home": 0.5, "p_draw": 0.3, "p_away": 0.2,
        "model_version": store.PRODUCTION_MODEL,
    }
    snap = store.Snapshot(
        predictions=pd.DataFrame([row]), closed=pd.DataFrame(),
        summary=pd.DataFrame(), kickoffs={}, updated_at=None,
        results={("2627", "Squadra Casa", "Squadra Fuori"): {
            "FTHG": 2.0, "FTAG": 1.0, "FTR": "H", "fonte_risultato": "understat"}},
    )
    (match,) = store._all_records(SEASON, snap)
    assert match["status"] == store.STATUS_PLAYED
    assert (match["goals_home"], match["goals_away"]) == (2, 1)
    assert match["actual_outcome"] == "H"
    assert match["result_source"] == "understat"
    assert match["rps"] is None, "metrics come from the archive only"
    assert match["correct"] is None, "metrics come from the archive only"


@pytest.mark.richiede_dati
def test_standings_hold_the_production_league_only() -> None:
    """
    `matches_master` holds the Big 5: a table filtered by season alone came out
    with 96 teams and Barcelona on top, under the title "Classifica Serie A".
    """
    table = client.get(f"/api/standings/{SEASON}").json()
    assert table["teams"] == 20, f"{table['teams']} teams: leagues are being mixed"


def test_season_summary_matches_the_archive() -> None:
    """
    The headline RPS must equal the archived cumulative RPS.

    If it does not, the two rows written after kickoff are being counted: they
    have a result but no metrics, and averaging them in would quietly improve
    the track record.
    """
    summary = client.get(f"/api/season/{SEASON}").json()
    for field in REQUIRED_SEASON_FIELDS:
        assert field in summary, f"missing field: {field}"

    archive = pd.read_csv(config.TRACK_RECORD / "rounds" / "riepilogo.csv")
    archive = archive[archive["season"].astype(str) == store.season_in(SEASON)]
    expected = float(archive.sort_values("matchday")["rps_cumulativo"].iloc[-1])
    assert abs(summary["rps_production"] - expected) < 1e-12
    assert summary["hits_denominator"] == summary["matches_resolved"]
    assert summary["rps_backtest_reference"] == config.TEST_RPS_REFERENCE


@pytest.mark.richiede_dati
def test_standings_arithmetic_holds() -> None:
    """
    The table is arithmetic, so it can be checked as arithmetic.

    Every invariant here would break silently in a table that still looks
    plausible: a match counted once, a draw scored as a win, a goal credited to
    one side only.
    """
    payload = client.get(f"/api/standings/{SEASON}").json()
    table = payload["table"]
    assert len(table) == payload["teams"]
    assert sum(row["played"] for row in table) == 2 * payload["matches_played"]
    assert sum(row["goals_for"] for row in table) == sum(
        row["goals_against"] for row in table)

    for row in table:
        assert row["played"] == row["won"] + row["drawn"] + row["lost"], row["team"]
        assert row["points"] == 3 * row["won"] + row["drawn"], row["team"]
        assert row["goal_difference"] == row["goals_for"] - row["goals_against"]


@pytest.mark.richiede_dati
def test_standings_form_matches_the_record() -> None:
    """
    La forma e' una sequenza, e deve combaciare con i totali della riga.

    Con quattro giornate giocate le due cose coincidono esattamente; piu'
    avanti la forma sara' un sottoinsieme, e allora vale il solo vincolo di
    lunghezza. Un errore qui produrrebbe una striscia plausibile e falsa.
    """
    table = client.get(f"/api/standings/{SEASON}").json()["table"]
    for row in table:
        assert len(row["form"]) == min(5, row["played"]), row["team"]
        assert set(row["form"]) <= {"W", "D", "L"}, row["team"]
        if row["played"] <= 5:
            assert row["form"].count("W") == row["won"], row["team"]
            assert row["form"].count("D") == row["drawn"], row["team"]
            assert row["form"].count("L") == row["lost"], row["team"]


@pytest.mark.richiede_dati
def test_standings_are_ordered_and_numbered() -> None:
    table = client.get(f"/api/standings/{SEASON}").json()["table"]
    assert [row["position"] for row in table] == list(range(1, len(table) + 1))
    points = [row["points"] for row in table]
    assert points == sorted(points, reverse=True), "points must never go back up"


@pytest.mark.richiede_dati
def test_standings_404_when_nothing_was_played() -> None:
    response = client.get("/api/standings/1999-00")
    assert response.status_code == 404
    assert "1999-00" in response.json()["detail"]


@pytest.mark.richiede_dati
def test_players_teams_are_the_tables_teams() -> None:
    """
    Understat writes "AC Milan" and "Parma Calcio 1913". A team name that the
    map misses would not raise: the player would just never be highlighted for
    his club, and a later join on the name would drop him.
    """
    teams = {row["team"] for row in client.get(f"/api/standings/{SEASON}").json()["table"]}
    payload = client.get(f"/api/players/{SEASON}?limit=50").json()
    for row in payload["scorers"] + payload["assists"]:
        assert row["team"] in teams, f"{row['player']}: unmapped team {row['team']!r}"


@pytest.mark.richiede_dati
def test_players_are_ranked_and_count_no_own_goals() -> None:
    payload = client.get(f"/api/players/{SEASON}?limit=50").json()
    goals = [row["goals"] for row in payload["scorers"]]
    assert goals == sorted(goals, reverse=True)
    for row in payload["scorers"]:
        assert 0 <= row["penalties"] <= row["goals"] <= row["shots"], row["player"]
        assert row["position"] == 1 + sum(g > row["goals"] for g in goals)

    # Goals scored in the table include own goals; the scorers' tally must not
    # exceed it. Equality would mean own goals are being credited to players.
    table = client.get(f"/api/standings/{SEASON}").json()["table"]
    shots = pd.read_parquet(store.default_sources().understat_shots,
                            columns=["league", "season", "result"])
    shots = shots[(shots["season"] == store.season_in(SEASON))
                  & shots["league"].isin(config.LEAGUES_PRODUZIONE)]
    assert (shots["result"] == "Goal").sum() <= sum(r["goals_for"] for r in table)


@pytest.mark.richiede_dati
def test_expected_points_arithmetic_holds() -> None:
    """3*p(win) + p(draw) per match: never above 3 a game, never below 0."""
    payload = client.get(f"/api/expected-points/{SEASON}").json()
    standings = {r["team"]: r for r in client.get(f"/api/standings/{SEASON}").json()["table"]}
    assert payload["total_games"] == 38
    assert len(payload["table"]) == len(standings)
    for row in payload["table"]:
        assert row["points"] == standings[row["team"]]["points"]
        assert row["predicted_matches"] <= row["played"]
        if row["expected_points_per_game"] is not None:
            assert 0 <= row["expected_points_per_game"] <= 3
            assert row["points_in_predicted"] <= row["points"]
            assert row["projected_points"] >= row["points"]


@pytest.mark.richiede_dati
def test_expected_points_never_use_unplayed_matches() -> None:
    """
    Summed per team, the upcoming round's probabilities would leak what
    `picks:read` gates. Only played matches may enter.
    """
    played: dict[str, int] = {}
    for match in client.get(f"/api/matches/{SEASON}").json():
        if match["goals_home"] is not None and match["p_home"] is not None:
            for team in (match["home_team"], match["away_team"]):
                played[team] = played.get(team, 0) + 1
    for row in client.get(f"/api/expected-points/{SEASON}").json()["table"]:
        assert row["predicted_matches"] == played.get(row["team"], 0), row["team"]


def test_market_hits_1x2_is_the_official_count() -> None:
    """
    The 1X2 row must be the headline hit count, on the same matches. If it
    were not, the home page would show two different "1X2 indovinati".
    """
    summary = client.get(f"/api/season/{SEASON}").json()
    payload = client.get(f"/api/market-hits/{SEASON}").json()
    first = payload["markets"][0]
    assert first["key"] == "1x2"
    assert (first["hits"], first["resolved"]) == (summary["hits"], summary["hits_denominator"])
    for market in payload["markets"]:
        assert market["resolved"] == payload["matches"], market["key"]
        assert 0 <= market["hits"] <= market["resolved"], market["key"]
        if market["outcomes"] == 2:
            assert market["base_rate"] is not None and 0 <= market["base_rate"] <= 1

    # The per-round tallies are the same predictions, regrouped.
    assert sum(r["hits"] for r in payload["by_round"]) == sum(
        m["hits"] for m in payload["markets"])
    assert sum(r["resolved"] for r in payload["by_round"]) == (
        payload["matches"] * len(payload["markets"]))


def test_picks_use_the_threshold_the_project_declared() -> None:
    """The main line comes from config, not from the caller."""
    payload = client.get(f"/api/picks/{SEASON}").json()
    assert payload["min_odds"] == config.QUOTA_MINIMA_SELEZIONE
    for selection in payload["with_min_odds"]:
        assert selection["fair_odds"] >= config.QUOTA_MINIMA_SELEZIONE


def test_picks_cannot_be_recut_by_the_request() -> None:
    """
    Query parameters must not move the main line.

    If they could, the dashboard would advertise one set of selections while
    the track record measured another — which is the whole reason this endpoint
    takes no odds parameter.
    """
    plain = client.get(f"/api/picks/{SEASON}").json()
    tampered = client.get(
        f"/api/picks/{SEASON}?min_odds=1.20&max_odds=1.30&quota=1.10").json()
    assert plain == tampered


def test_picks_are_one_row_per_match() -> None:
    payload = client.get(f"/api/picks/{SEASON}").json()
    for view in ("most_probable", "with_min_odds"):
        rows = payload[view]
        assert rows, view
        keys = [(r["matchday"], r["home_team"], r["away_team"]) for r in rows]
        assert len(keys) == len(set(keys)), f"{view}: a match must appear once"

    scored = [r for r in payload["with_min_odds"] if r["won"] is not None and r["valid"]]
    assert payload["with_min_odds_resolved"] == len(scored)
    assert payload["with_min_odds_won"] == sum(1 for r in scored if r["won"])


def test_default_band_is_the_declared_one() -> None:
    """1.30-1.40 by default: below it the market pays too little to be a bet."""
    payload = client.get(f"/api/selections/{SEASON}").json()
    assert payload["min_odds"] == 1.30
    assert payload["max_odds"] == 1.40
    assert all(1.30 <= s["fair_odds"] <= 1.40 for s in payload["selections"])


def test_selections_respect_the_band() -> None:
    payload = client.get(
        f"/api/selections/{SEASON}?min_odds=1.30&max_odds=1.40").json()
    assert payload["count"] > 0, "rounds 3 and 4 have selections in this band"

    for selection in payload["selections"]:
        assert 1.30 <= selection["fair_odds"] <= 1.40
        for field in REQUIRED_SELECTION_FIELDS:
            assert field in selection, f"missing field: {field}"
        assert selection["market"] not in payload["excluded_markets"]
        if selection["market"] not in ("1", "X", "2"):
            # The register prices 1X2 and nothing else. Anything here would be
            # an average margin dressed up as a measurement.
            assert selection["book_odds"] is None

    assert payload["won"] <= payload["resolved"] <= payload["count"]
    assert payload["matches_covered"] <= payload["matches_total"]


def test_best_per_match_is_one_row_per_match_and_the_most_probable() -> None:
    """
    The view that answers "what do I actually bet on this match".

    Two invariants: one row per match, and that row is the highest probability
    available inside the band — otherwise the panel would be showing a pick
    that is not the best one while calling it that.
    """
    payload = client.get(
        f"/api/selections/{SEASON}?min_odds=1.30&max_odds=1.40").json()
    best = payload["best_per_match"]
    assert best, "the band has selections, so it has a best one per match"

    keys = [(s["matchday"], s["home_team"], s["away_team"]) for s in best]
    assert len(keys) == len(set(keys)), "a match must appear once"
    assert len(keys) == payload["matches_covered"]

    by_match: dict[tuple, float] = {}
    for selection in payload["selections"]:
        key = (selection["matchday"], selection["home_team"], selection["away_team"])
        by_match[key] = max(by_match.get(key, 0.0), selection["probability"])
    for selection in best:
        key = (selection["matchday"], selection["home_team"], selection["away_team"])
        assert selection["probability"] == by_match[key]

    scored = [s for s in best if s["won"] is not None and s["valid"]]
    assert payload["best_resolved"] == len(scored)
    assert payload["best_won"] == sum(1 for s in scored if s["won"])


def test_selections_exclude_invalid_rows_from_the_denominator() -> None:
    """A prediction written after kickoff has a result but must not be scored."""
    payload = client.get(
        f"/api/selections/{SEASON}?min_odds=1.20&max_odds=1.50").json()
    scored = [s for s in payload["selections"] if s["won"] is not None and s["valid"]]
    assert payload["resolved"] == len(scored)
    assert payload["won"] == sum(1 for s in scored if s["won"])

    late = [s for s in payload["selections"] if not s["valid"]]
    if late:
        assert all(s["goals_home"] is not None for s in late), "the result is known"


def test_unplayed_selection_has_null_outcome() -> None:
    payload = client.get(
        f"/api/selections/{SEASON}?min_odds=1.10&max_odds=2.00").json()
    for selection in payload["selections"]:
        if selection["status"] == store.STATUS_PREDICTED:
            assert selection["won"] is None, "an unplayed bet has not been won"


def test_every_market_can_be_resolved() -> None:
    """
    `all_markets` is allowed to grow; `resolve` must never fall behind it.

    If a market were added upstream and not handled here, the dashboard would
    quietly report "not won" on bets that won — a wrong number that raises
    nothing. This walks the real market list instead of a copy of it.
    """
    from backend.api.selections import resolve

    from goalmodel.models.baseline import all_markets

    markets = all_markets(np.array([1.6]), np.array([1.1])).columns
    for market in markets:
        assert isinstance(resolve(market, 2, 1, "H"), bool), market


def test_selection_band_is_validated() -> None:
    response = client.get(f"/api/selections/{SEASON}?max_odds=1.10&min_odds=1.50")
    assert response.status_code == 404
    assert "1.5" in response.json()["detail"]


def test_missing_data_is_404_with_a_readable_message() -> None:
    response = client.get("/api/season/1999-00")
    assert response.status_code == 404
    detail = response.json()["detail"]
    assert "1999-00" in detail and SEASON in detail, detail

    response = client.get(f"/api/rounds/{SEASON}/99")
    assert response.status_code == 404
    assert "99" in response.json()["detail"]


def test_filters() -> None:
    napoli = client.get(f"/api/matches/{SEASON}?team=Napoli").json()
    assert napoli and all("Napoli" in (m["home_team"], m["away_team"]) for m in napoli)

    late = client.get(f"/api/matches/{SEASON}?from=2026-09-12").json()
    assert late and all((m["kickoff_utc"] or m["match_date"])[:10] >= "2026-09-12"
                        for m in late)

    assert client.get(f"/api/matches/{SEASON}?status=nonsense").status_code == 404


def test_read_only_routes() -> None:
    """
    Only /api/auth may write. Everything else stays GET-only.

    THIS TEST WAS VACUOUS AND PASSED ANYWAY. It walked `app.routes`, which
    since FastAPI 0.141 holds one `_IncludedRouter` wrapper per included
    router instead of the routes themselves — so it iterated four
    documentation endpoints, found no write methods, and reported success.
    `iter_routes` descends into the wrappers; the assertion below is the same
    one, now actually looking at the endpoints.
    """
    from backend.api import WRITABLE_PREFIX, iter_routes

    allowed = {"GET", "HEAD", "OPTIONS"}
    seen = list(iter_routes(app))
    # If this ever drops back to the handful of docs routes, the walker has
    # gone blind again and every assertion below becomes meaningless.
    assert len(seen) > 10, f"only {len(seen)} routes visible: the walker is blind again"

    for path, methods in seen:
        if path.startswith(WRITABLE_PREFIX):
            continue
        assert not (methods - allowed), f"write route outside auth: {methods} {path}"


def test_the_write_guard_actually_fires() -> None:
    """
    A guard nobody has seen fail is not a guard.

    Given the previous one silently stopped working for months, this adds a
    write route outside /api/auth and checks startup refuses it.
    """
    from backend.api import _assert_read_only_routes, create_app
    from fastapi import APIRouter

    offending = APIRouter()

    @offending.post("/api/danger")
    def danger() -> dict:
        return {}

    app_under_test = create_app()
    app_under_test.include_router(offending)
    with pytest.raises(RuntimeError, match="may write"):
        _assert_read_only_routes(app_under_test)


def test_no_route_can_write_the_track_record() -> None:
    """
    The guarantee that survived adding authentication.

    A prediction is worth something only if it was written before kick-off by
    a process that did not know the result. Auth writes rows to Postgres; no
    HTTP route may touch the registry on disk.
    """
    from backend.api import WRITABLE_PREFIX, iter_routes

    writers = [p for p, m in iter_routes(app) if m - {"GET", "HEAD", "OPTIONS"}]
    assert writers, "no write routes at all: this test would pass vacuously"
    for path in writers:
        assert path.startswith(WRITABLE_PREFIX), (
            f"{path} can write and is outside {WRITABLE_PREFIX}")


def test_no_model_is_loaded() -> None:
    """
    Importing the API must not pull in LightGBM.

    IN A SUBPROCESS, AND THAT IS THE POINT. Read on the shared interpreter,
    `sys.modules` says what the whole test session has imported, not what the
    API imports: any earlier test that fits a model makes this one pass for
    the wrong reason, and the day someone moves `import lightgbm` to module
    level it would keep passing. A fresh interpreter answers the question that
    was actually asked.
    """
    codice = (
        "import sys; import backend.api; "
        "pesanti = [m for m in ('lightgbm', 'sklearn', 'statsmodels') if m in sys.modules]; "
        "print(','.join(pesanti)); "
        "sys.exit(1 if pesanti else 0)"
    )
    esito = subprocess.run([sys.executable, "-c", codice],
                           capture_output=True, text=True, check=False)
    assert esito.returncode == 0, (
        f"importing the API pulled in {esito.stdout.strip()}: "
        "keep heavy imports inside functions"
    )


def test_writes_are_refused() -> None:
    """The guard, not the promise: a write under track_record/ must raise."""
    try:
        pd.DataFrame({"a": [1]}).to_csv(config.TRACK_RECORD / "_forbidden.csv")
    except PermissionError:
        pass
    else:
        (config.TRACK_RECORD / "_forbidden.csv").unlink(missing_ok=True)
        raise AssertionError("a write under track_record/ was not refused")


def test_cache_headers() -> None:
    """
    The ETag and the 304, which survive `no-store`.

    This used to assert `max-age`, back when the API was public and the header
    was `public, max-age=300`. The header is now `private, no-store` — see
    `test_no_shared_cache_may_hold_a_signed_in_response` for why — so what is
    checked here is the part that still has to work: a client holding a tag and
    revalidating deliberately gets a 304 with an empty body.
    """
    response = client.get(f"/api/season/{SEASON}")
    etag = response.headers.get("etag")
    assert etag
    again = client.get(f"/api/season/{SEASON}", headers={"If-None-Match": etag})
    assert again.status_code == 304, "an unchanged track record must answer 304"
    # A 304 must carry NO body. uvicorn sets Content-Length to 0 on it and
    # raises if bytes follow; TestClient does not, so without this assertion
    # the bug only shows up against the real server — as it did.
    assert again.content == b"", "a 304 must have an empty body"


def test_etag_identifies_the_resource() -> None:
    """
    One tag per URL, not one tag for the whole API.

    A shared tag means a cache can answer 304 for a resource whose content it
    never had. It also has to change when the payload's shape changes, or a
    redeployed field stays invisible behind a stale cache.
    """
    season_tag = client.get(f"/api/season/{SEASON}").headers["etag"]
    rounds_tag = client.get(f"/api/rounds/{SEASON}").headers["etag"]
    band_tag = client.get(
        f"/api/selections/{SEASON}?min_odds=1.30&max_odds=1.40").headers["etag"]
    other_band = client.get(
        f"/api/selections/{SEASON}?min_odds=1.20&max_odds=1.50").headers["etag"]

    assert len({season_tag, rounds_tag, band_tag, other_band}) == 4


def test_etag_follows_the_configuration() -> None:
    """
    A setting that changes the answer must change the tag.

    Lowering QUOTA_MINIMA_SELEZIONE from 1.50 to 1.30 changed /api/picks
    without touching a data file: the tag stayed put, the browser got 304 on
    every revalidation, and the closed rounds showed the old picks forever.
    """
    url = f"/api/picks/{SEASON}"
    prima = client.get(url)
    originale = config.QUOTA_MINIMA_SELEZIONE
    try:
        config.QUOTA_MINIMA_SELEZIONE = originale + 0.05
        dopo = client.get(url, headers={"If-None-Match": prima.headers["etag"]})
    finally:
        config.QUOTA_MINIMA_SELEZIONE = originale

    assert dopo.headers["etag"] != prima.headers["etag"], "the tag ignored the setting"
    assert dopo.status_code == 200, "a changed answer must not be served as 304"
    assert dopo.json()["min_odds"] == round(originale + 0.05, 2)


def test_openapi_file_is_in_sync() -> None:
    """
    `frontend/openapi.json` is the file handed to the frontend: it must not age in
    silence. Same idea as the golden sample in test_production_unchanged.
    """
    path = config.ROOT / "frontend" / "openapi.json"
    assert path.exists(), "run: python -m backend.api --export-openapi frontend/openapi.json"
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk == app.openapi(), (
        "frontend/openapi.json is stale: re-export it with "
        "'python -m backend.api --export-openapi frontend/openapi.json'")


def main() -> None:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print(f"  {test.__name__:<48} ok")
    print(f"\nAPI: {len(tests)} controlli superati")


if __name__ == "__main__":
    main()


def test_no_shared_cache_may_hold_a_signed_in_response() -> None:
    """
    `public` WAS THE HEADER, AND IT STOPPED BEING TRUE IN PHASE 2.

    Every route here needs a session. `Cache-Control: public` is an instruction
    to shared caches, so a CDN or a company proxy in front of this API was
    allowed to store one caller's answer and hand it to the next — and
    `stale-while-revalidate=3600` let it keep doing so for an hour after
    expiry. Nothing in a response shows it: the leak happens in a machine
    nobody here controls.

    The reason HTTP did not save us is worth naming, because it is the usual
    one: the protections for authenticated responses key on the
    `Authorization` header, and this API authenticates with a cookie.
    """
    client = TestClient(app)
    for path in (f"/api/season/{SEASON}", f"/api/rounds/{SEASON}",
                 f"/api/track-record/{SEASON}", f"/api/picks/{SEASON}",
                 f"/api/selections/{SEASON}", "/api/health"):
        header = client.get(path).headers.get("cache-control", "")
        assert "public" not in header, \
            f"{path} tells shared caches they may keep it: {header!r}"
        assert "no-store" in header, \
            f"{path} does not forbid storing the response: {header!r}"
        assert "cookie" in client.get(path).headers.get("vary", "").lower(), \
            f"{path} does not declare that its body depends on the session"

    # The ETag does not know who is asking, which is correct while every
    # signed-in caller gets the same body and wrong the day a subscription
    # tier filters it. `docs/MODELLO_DI_BUSINESS.md` names that as the next
    # step; `Vary: Cookie` above is what keeps a cache honest in the meantime.
    assert client.get(f"/api/picks/{SEASON}").headers["etag"] == \
        client.get(f"/api/picks/{SEASON}").headers["etag"]


def test_the_browser_preflight_passes_with_the_headers_the_dashboard_sends() -> None:
    """
    A PREFLIGHT THAT FAILS LOOKS LIKE A SERVER THAT IS DOWN.

    `allow_headers` listed only `content-type`. That is a CORS safelisted
    header, so sign-in worked and looked like proof the whole thing worked —
    but `ngrok-skip-browser-warning`, which `frontend/src/api/client.ts` puts on
    every data request, is not safelisted, and Starlette answers a preflight
    asking for an unlisted header with 400. Every dashboard GET failed before
    it was sent, and the interface said "non riesco a contattare l'API" about a
    server that was up and answering that very request over curl.

    Same origin hides it, which is why production never showed it and the repo
    split would have.
    """
    client = TestClient(app)
    origin = "http://localhost:5173"
    for asked in ("accept, ngrok-skip-browser-warning", "content-type", "if-none-match"):
        r = client.options(f"/api/picks/{SEASON}", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": asked,
        })
        assert r.status_code == 200, \
            f"preflight refused for {asked!r}: {r.status_code}"
        assert r.headers["access-control-allow-origin"] == origin


# --- the free tier ----------------------------------------------------------

def _anonymous() -> TestClient:
    """A client with the signed-in override removed, i.e. nobody."""
    from backend.auth.deps import current_principal, current_session, current_user, viewer
    for dep in (current_principal, current_user, current_session):
        app.dependency_overrides[dep] = _refuse
    app.dependency_overrides[viewer] = lambda: None
    return TestClient(app)


def _refuse():
    from fastapi import HTTPException, status
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not signed in")


def test_the_history_is_free_and_the_upcoming_round_is_not() -> None:
    """
    THE FREE/PAID LINE, WHICH IS THE PRODUCT.

    Everything already played is public: the result is in the newspaper, and
    what this project adds is the prediction written before kick-off beside it.
    Proof withheld convinces nobody. What is worth money is the round that has
    not kicked off, so an anonymous caller must see the played matches and
    none of the others.
    """
    anon = _anonymous()
    try:
        for path in (f"/api/season/{SEASON}", f"/api/rounds/{SEASON}",
                     f"/api/track-record/{SEASON}",
                     f"/api/matches/{SEASON}", f"/api/picks/{SEASON}",
                     f"/api/selections/{SEASON}", "/api/health"):
            assert anon.get(path).status_code == 200, f"{path} must be public"

        for match in anon.get(f"/api/matches/{SEASON}").json():
            assert match["goals_home"] is not None, \
                f"an unplayed match reached an anonymous caller: {match['home_team']}"

        picks = anon.get(f"/api/picks/{SEASON}").json()
        for key in ("most_probable", "with_min_odds"):
            for sel in picks[key]:
                assert sel["goals_home"] is not None, \
                    f"an unplayed selection reached an anonymous caller in {key}"

        # Operational detail is not content and stays behind the session.
        assert anon.get("/api/status").status_code == 401
    finally:
        app.dependency_overrides.clear()


@pytest.mark.richiede_dati
def test_standings_are_public() -> None:
    anon = _anonymous()
    try:
        assert anon.get(f"/api/standings/{SEASON}").status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_the_classic_model_is_free_and_the_ai_is_paid(monkeypatch) -> None:
    """
    THE LINE, SINCE 2 DECEMBER 2026: THE MODEL, NOT THE ROUND.

    The classic model (M1) is the free version, upcoming matches included.
    The AI model on matches not yet played is what a subscription buys.

    The filter has to BITE, and on the real track record it cannot: every
    match in it has been played. The unplayed match is therefore injected.
    """
    from backend.api import ml as ml_mod

    resolved = client.get(f"/api/matches/{SEASON}").json()[0]
    upcoming = dict(resolved, home_team="Monza", away_team="Sassuolo", matchday=38,
                    goals_home=None, goals_away=None, actual_outcome=None,
                    rps=None, correct=None, status=store.STATUS_PREDICTED)
    monkeypatch.setattr(store, "matches", lambda *a, **k: [resolved, upcoming])

    def ai_round(*a, **k):
        base = {"matchday": 38, "status": None, "lambda_home_ml": 1.2, "lambda_away_ml": 1.1,
                "lambda_home_market": 1.3, "lambda_away_market": 1.0,
                "max_divergence_1x2": 0.02, "markets": []}
        return {"season": SEASON, "matchday": 38, "model": ml_mod.MODEL,
                "written_at": None, "certified": True, "matches": [
                    dict(base, home_team=resolved["home_team"], away_team=resolved["away_team"],
                         kickoff_utc=resolved["kickoff_utc"],
                         goals_home=resolved["goals_home"], goals_away=resolved["goals_away"]),
                    dict(base, home_team="Monza", away_team="Sassuolo",
                         kickoff_utc="2099-01-01T15:00:00Z", goals_home=None, goals_away=None)]}

    monkeypatch.setattr(ml_mod, "round_ml", ai_round)

    paid_ai = client.get(f"/api/ml/{SEASON}/38").json()["matches"]
    assert len(paid_ai) == 2, "a subscriber sees the AI on the round not yet played"

    anon = _anonymous()
    try:
        free_classic = anon.get(f"/api/matches/{SEASON}").json()
        free_ai = anon.get(f"/api/ml/{SEASON}/38").json()["matches"]
    finally:
        app.dependency_overrides.clear()

    assert len(free_classic) == 2, "the classic model is free, upcoming matches included"
    assert [m["home_team"] for m in free_ai] == [resolved["home_team"]],         "the AI on an unplayed match reached an anonymous caller"


def test_the_free_window_is_the_last_month_with_a_floor() -> None:
    """
    For the AI's history: recent and played is free; older needs a session.

    THE FLOOR IS THE PART WORTH TESTING. Serie A stops for three months, and a
    bare 30-day window would empty the public pages exactly when someone has
    time to read them. The most recent matchday stays free however old it is.
    """
    from backend.api.routes import FREE_WINDOW_DAYS, only_played

    recent = {"home_team": "A", "matchday": 5, "goals_home": 1,
              "kickoff_utc": "2026-09-20T18:00:00+00:00"}
    old = {"home_team": "Vecchia", "matchday": 1, "goals_home": 1,
           "kickoff_utc": "2026-06-01T18:00:00+00:00"}
    assert [m["matchday"] for m in only_played([old, recent], None)] == [5],         f"a match older than {FREE_WINDOW_DAYS} days is free"
    assert len(only_played([old], None)) == 1,         "the public pages went empty during the summer break"


# ---------------------------------------------------------------------------
# The machine-learning model (M5), as a second opinion
# ---------------------------------------------------------------------------

def _ml_sources(tmp: str, rows: list[dict] | None = None) -> store.Sources:
    """A track record folder holding only the rows given, M1's and the AI's."""
    import dataclasses

    track = Path(tmp) / "track_record"
    (track / "rounds").mkdir(parents=True)
    cols = ["timestamp_prediction", "model_version", "league", "season", "matchday",
            "match_date", "home_team", "away_team", "lambda_home", "lambda_away",
            "p_home", "p_draw", "p_away", "p_over25", "p_btts", "odds_home",
            "odds_draw", "odds_away", "odds_source"]
    pd.DataFrame(rows or [], columns=cols).to_csv(track / "predictions_log.csv", index=False)
    return dataclasses.replace(store.default_sources(),
                               predictions_log=track / "predictions_log.csv",
                               rounds_dir=track / "rounds",
                               rounds_summary=track / "rounds" / "riepilogo.csv")


def _log_row(model: str, lam_h: float, lam_a: float) -> dict:
    return dict(timestamp_prediction="2026-10-16T14:00:00+00:00", model_version=model,
                league="ITA-Serie A", season="2627", matchday=7,
                match_date="2026-10-17T00:00:00", home_team="Squadra Casa",
                away_team="Squadra Fuori", lambda_home=lam_h, lambda_away=lam_a,
                p_home=0.5, p_draw=0.25, p_away=0.25, p_over25=0.5, p_btts=0.5,
                odds_home=2.0, odds_draw=3.3, odds_away=4.0, odds_source="B365-fixtures")


def test_ml_markets_are_recomputed_from_the_saved_goal_expectations() -> None:
    """
    Every market comes from the two lambdas in the registry, through the same
    score matrix as M1 and the weekly report — never from a second formula.
    """
    from backend.api import ml

    from goalmodel.models.baseline import all_markets

    with tempfile.TemporaryDirectory() as tmp:
        src = _ml_sources(tmp, [_log_row(store.PRODUCTION_MODEL, 1.7, 1.0),
                                _log_row(ml.AI_MODEL, 1.8, 0.9)])
        payload = ml.round_ml(SEASON, 7, src=src)
        assert payload is not None and payload["certified"] is True
        (match,) = payload["matches"]
        assert (match["lambda_home_market"], match["lambda_away_market"]) == (1.7, 1.0)
        expected = all_markets(np.array([1.8]), np.array([0.9]), rho=config.DC_RHO)
        by_name = {m["market"]: m for m in match["markets"]}
        for name in ("1", "X", "2", "gol-gol", "over 2.5", "under 3.5"):
            assert abs(by_name[name]["p_ml"] - float(expected[name].iloc[0])) < 1e-12
        picks = [m for m in match["markets"] if m["group"] == "1X2" and m["pick"]]
        assert [m["market"] for m in picks] == ["1"], "one pick per group, the likeliest"


def test_ml_without_registry_rows_is_absent_not_an_error() -> None:
    from backend.api import ml

    with tempfile.TemporaryDirectory() as tmp:
        assert ml.round_ml(SEASON, 7, src=_ml_sources(tmp)) is None
    assert client.get(f"/api/ml/{SEASON}/39").status_code == 404


def test_ml_picks_follow_the_same_rule_as_m1() -> None:
    """
    The AI picks are M1's code path with M5's goal expectations: if the same
    lambdas go in, the same picks must come out. Anything else would mean the
    two buttons apply two different rules, and the comparison would be about
    the rule rather than the model.
    """
    from backend.api import selections

    m1 = selections.picks("2627")
    same = {(r["matchday"], r["home_team"], r["away_team"]): (r["lambda_home"], r["lambda_away"])
            for r in store.matches("2627") if r["lambda_home"] is not None}
    again = selections.picks("2627", lambdas=same)
    assert [(r["home_team"], r["market"]) for r in again["with_min_odds"]] ==            [(r["home_team"], r["market"]) for r in m1["with_min_odds"]]
    assert client.get(f"/api/picks-ml/{SEASON}").status_code == 200


def test_ml_team_gathers_one_teams_matches() -> None:
    """Every row is the team's, from a matchday M5 was run on; none twice."""
    from backend.api import ml as ml_mod

    rows = client.get(f"/api/ml-team/{SEASON}", params={"team": "Napoli"}).json()
    assert all("Napoli" in (r["home_team"], r["away_team"]) for r in rows)
    assert {r["matchday"] for r in rows} <= set(ml_mod.available(SEASON))
    assert len({(r["home_team"], r["away_team"]) for r in rows}) == len(rows)
    assert client.get(f"/api/ml-team/{SEASON}", params={"team": "Nessuno"}).json() == []


@pytest.mark.richiede_dati
def test_fixtures_are_the_calendar_not_the_track_record() -> None:
    """A round exists before it is predicted; nothing in it carries a probability."""
    rows = client.get(f"/api/fixtures/{SEASON}", params={"matchday": 8}).json()
    assert len(rows) == 10, "a Serie A round has ten matches"
    assert all(r["matchday"] == 8 for r in rows)
    assert all(not any(k.startswith("p_") or k.startswith("lambda") for k in r) for r in rows), \
        "the calendar carries no model output"
    whole = client.get(f"/api/fixtures/{SEASON}").json()
    assert len(whole) == 380


def test_ml_track_record_scores_m1_like_the_track_record() -> None:
    """
    The classic model's RPS here must BE the archived one, round by round.

    If it is not, the comparison with the AI is not on the same scale and
    the page would be comparing two different things under one name.
    """
    tr = client.get(f"/api/ml-track-record/{SEASON}").json()
    archived = {r["matchday"]: r["rps"] for r in client.get(f"/api/rounds/{SEASON}").json()
                if r["closed"] and r["rps"] is not None}
    for rnd in tr["rounds"]:
        if rnd["matchday"] in archived and rnd["matches"] == 10:
            assert abs(rnd["rps_classic"] - archived[rnd["matchday"]]) < 1e-6, rnd["matchday"]
    assert tr["matches"] == len(tr["per_match"])
    assert tr["ai_better"] + tr["classic_better"] <= tr["matches"]
    if tr["n_rounds"] > 1:
        assert tr["ci_low"] <= tr["difference"] <= tr["ci_high"]
