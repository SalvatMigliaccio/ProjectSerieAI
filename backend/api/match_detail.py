"""
The match page: one match, with the context around its prediction.

TWO KINDS OF CONTENT, AND THE PAGE MUST NOT MIX THEM UP.

  * FACTS: the two teams' recent form (results, goals, xG, shots, shots on
    target, corners, PPDA) and the absentees WhoScored lists. They already
    happened, or are published by someone else, and none of them is an input
    of M1: the prediction is the opening line of the market with the margin
    removed. Showing them next to the probabilities must not suggest the model
    weighed them. The response says so in `context_note`, and the page repeats
    it.
  * THE PREDICTION, unfolded: exact scores and the distribution of total goals,
    from the two lambdas in the registry through `models.baseline.score_matrix`,
    the same matrix every market comes from. It is gated exactly like the
    round: a match that has not been played is visible only to who may see
    the coming round (`routes.only_played`).

SHOTS AND CORNERS: A SECONDARY MODEL, ONLY WHERE IT WON. M1 predicts goals and
nothing else. Shots and corners come from STAT1 (`models/statistiche.py`),
measured in walk-forward against the averages; `team_stats` shows its value
only for the statistics that beat them, and the average elsewhere.

FORM IS CONTINUOUS ACROSS SEASONS, like the features (rule 4): the last five
league matches are the last five, whether or not August is in between. And it
is computed strictly BEFORE the match date, so a played match shows the form
it was played with, not the form after it.

THE STATS LAG THE RESULTS. Shots and corners come only from football-data,
which updates a couple of times a week; `data_through` says up to which match
each team's figures go, instead of averaging silently over fewer games.

READ ONLY. Reads `matches_master` and the absentees snapshot through `store`,
writes nothing, trains nothing.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import numpy as np
import pandas as pd

from goalmodel import config

from . import store

log = logging.getLogger("api.match_detail")

LAST = 5          # matches in the form window
TOP_SCORES = 8    # exact scores listed
MAX_TOTAL = 6     # total goals bucket: 0..5 and "6+"

# (output name, home-side column, away-side column). "for" is the team's own
# figure, "against" the opponent's in the same match.
STATS = (
    ("goals", "FTHG", "FTAG"),
    ("xg", "home_xg", "away_xg"),
    ("shots", "HS", "AS"),
    ("shots_on_target", "HST", "AST"),
    ("corners", "HC", "AC"),
)
# PPDA is the team's own pressing (passes allowed per defensive action): it
# has no "against" that means anything to a reader, so it is reported alone.
PPDA = ("home_ppda", "away_ppda")

REASONS = {
    "injured": "infortunato",
    "injured doubtful": "in dubbio",
    "suspended": "squalificato",
    "suspended doubtful": "in dubbio (squalifica)",
}

CONTEXT_NOTE = (
    "Forma e assenze sono contesto: la previsione di M1 viene dalle quote di "
    "apertura e non le usa. Tiri e angoli sono medie delle ultime partite, "
    "non previsioni."
)


# ---------------------------------------------------------------------------
# Form
# ---------------------------------------------------------------------------

def _long(master: pd.DataFrame) -> pd.DataFrame:
    """One row per team per played match, with the stats on the team's side."""
    played = master[master["FTHG"].notna() & master["FTAG"].notna()]

    def col(name: str) -> pd.Series:
        # A column a source stopped publishing becomes null averages, never a
        # crash of the page: the schema check guards keys and results, not stats.
        if name not in played:
            return pd.Series(np.nan, index=played.index)
        return pd.to_numeric(played[name], errors="coerce")

    sides = []
    for side, other, venue in (("home", "away", "H"), ("away", "home", "A")):
        own = {name: (h if side == "home" else a) for name, h, a in STATS}
        opp = {name: (a if side == "home" else h) for name, h, a in STATS}
        frame = pd.DataFrame({
            "date": pd.to_datetime(played["date"]),
            "season": played["season"].astype(str),
            "team": played[f"{side}_team"],
            "opponent": played[f"{other}_team"],
            "venue": venue,
        })
        for name in own:
            frame[f"{name}_for"] = col(own[name])
            frame[f"{name}_against"] = col(opp[name])
        frame["ppda"] = col(PPDA[0] if side == "home" else PPDA[1])
        sides.append(frame)
    return pd.concat(sides, ignore_index=True).sort_values("date", kind="stable")


@lru_cache(maxsize=2)
def _long_cached(stamp: tuple, src: store.Sources) -> pd.DataFrame:
    """
    The long frame, rebuilt only when the master changes (`stamp`).

    Reading 22k rows x 223 columns on every page view would make the match
    page the slowest of the API for a frame that changes twice a week.
    """
    master = store.read_master(src)
    return _long(master[master["league"].isin(config.LEAGUES_PRODUZIONE)])


def _outcome(scored: float, conceded: float) -> str:
    return "W" if scored > conceded else "L" if scored < conceded else "D"


def _averages(rows: pd.DataFrame) -> dict:
    out: dict[str, float | None] = {}
    for name, _, _ in STATS:
        for verso in ("for", "against"):
            values = rows[f"{name}_{verso}"].dropna()
            out[f"{name}_{verso}"] = store._opt_float(values.mean()) if len(values) else None
    ppda = rows["ppda"].dropna()
    out["ppda"] = store._opt_float(ppda.mean()) if len(ppda) else None
    return out


def _window(rows: pd.DataFrame) -> dict:
    """The last `LAST` rows: the sequence, the averages, and how far they reach."""
    recent = rows.tail(LAST)
    matches = [
        {
            "date": store._iso(r.date),
            "opponent": r.opponent,
            "venue": r.venue,
            "goals_for": int(r.goals_for),
            "goals_against": int(r.goals_against),
            "outcome": _outcome(r.goals_for, r.goals_against),
        }
        for r in recent.itertuples(index=False)
    ]
    return {
        "matches": matches,
        "n": len(recent),
        "points": sum({"W": 3, "D": 1}.get(m["outcome"], 0) for m in matches),
        "averages": _averages(recent),
        "data_through": store._iso(recent["date"].max()) if len(recent) else None,
    }


def team_form(long: pd.DataFrame, team: str, before: pd.Timestamp, venue: str) -> dict:
    """
    Form of one team before a date: overall, and at the venue of this match.

    The venue window is the team's last matches AT HOME for the home side and
    AWAY for the away side: the question a reader asks about Sassuolo-Napoli is
    how Napoli does away, not on average.
    """
    rows = long[(long["team"] == team) & (long["date"] < before)]
    return {
        "team": team,
        "overall": _window(rows),
        "at_venue": _window(rows[rows["venue"] == venue]),
    }


# ---------------------------------------------------------------------------
# Absentees
# ---------------------------------------------------------------------------

def _absentees(snapshot: pd.DataFrame | None, season: str, home: str, away: str) -> dict:
    """
    Who is missing, per side, from the snapshot of the coming round.

    `available` is false when the snapshot does not cover the match — never
    downloaded, or a match outside the coming round. It is NOT the same as an
    empty list, which means WhoScored lists nobody.
    """
    empty = {"available": False, "downloaded_at": None, "home": [], "away": []}
    if snapshot is None or snapshot.empty:
        return empty
    rows = snapshot[(snapshot["season"].astype(str) == season)
                    & (snapshot["home_team"] == home) & (snapshot["away_team"] == away)]
    if rows.empty:
        return empty

    def side(team: str) -> list[dict]:
        part = rows[(rows["team"] == team) & rows["player"].notna()]
        return [
            {
                "player": str(r.player),
                "reason": store._opt_str(r.reason),
                "reason_label": REASONS.get(str(r.reason), store._opt_str(r.reason)),
                "doubtful": "doubtful" in str(r.reason),
            }
            for r in part.sort_values("player").itertuples(index=False)
        ]

    return {
        "available": True,
        "downloaded_at": store._iso(pd.to_datetime(rows["downloaded_at"]).max()),
        "home": side(home),
        "away": side(away),
    }


# ---------------------------------------------------------------------------
# The prediction, unfolded
# ---------------------------------------------------------------------------

def distribution(lam_home: float, lam_away: float) -> dict:
    """
    Exact scores and total goals from the two lambdas, at the registry's rho.

    `config.DC_RHO`, the rho M1 is logged with, and not the parallel -0.16:
    the exact scores of the main line must be the ones its 1X2 sums up to.
    """
    from goalmodel.models.baseline import score_matrix

    mat = score_matrix(np.array([lam_home]), np.array([lam_away]), rho=config.DC_RHO)[0]
    k = mat.shape[0]
    cells = sorted(((float(mat[i, j]), i, j) for i in range(k) for j in range(k)), reverse=True)
    scores = [{"home": i, "away": j, "p": p} for p, i, j in cells[:TOP_SCORES]]

    idx = np.arange(k)
    total = idx[:, None] + idx[None, :]
    totals = [{"goals": str(g), "p": float(mat[total == g].sum())} for g in range(MAX_TOTAL)]
    totals.append({"goals": f"{MAX_TOTAL}+", "p": float(mat[total >= MAX_TOTAL].sum())})
    return {"scores": scores, "total_goals": totals, "rho": config.DC_RHO}


# ---------------------------------------------------------------------------
# Shots and corners
# ---------------------------------------------------------------------------

STAT_KEYS = ("shots", "shots_on_target", "corners")


def team_stats(match: dict, form_home: dict, form_away: dict,
               preds: pd.DataFrame | None, with_prediction: bool) -> list[dict]:
    """
    Per statistic: STAT1's expected value, or the last-5 average, and which.

    THE MODEL ONLY WHERE IT EARNED IT. A statistic is shown as a prediction
    only if it is in `models.statistiche.VALIDATE` — the ones that beat the
    averages in walk-forward — and only to who may see the prediction: it is
    model output, so it follows the paywall like the score distribution.
    Everything else is the average, a fact, labelled `average`.
    """
    from goalmodel.models.statistiche import VALIDATE

    row = None
    if with_prediction and preds is not None and not preds.empty:
        hit = preds[(preds["season"].astype(str) == store.season_in(match["season"]))
                    & (preds["home_team"] == match["home_team"])
                    & (preds["away_team"] == match["away_team"])]
        if not hit.empty:
            row = hit.iloc[0]

    out = []
    for stat in STAT_KEYS:
        if row is not None and stat in VALIDATE:
            out.append({"stat": stat, "source": "model",
                        "home": store._opt_float(row[f"home_{stat}"]),
                        "away": store._opt_float(row[f"away_{stat}"])})
        else:
            out.append({"stat": stat, "source": "average",
                        "home": form_home["overall"]["averages"][f"{stat}_for"],
                        "away": form_away["overall"]["averages"][f"{stat}_for"]})
    return out


# ---------------------------------------------------------------------------

def match_detail(match: dict, src: store.Sources | None = None,
                 with_prediction: bool = True) -> dict:
    """
    The page of one match, given its record from `store.round_matches`.

    `with_prediction` is decided by the route, which knows the viewer: the
    facts are public, the unfolded prediction follows the paywall.
    """
    src = src or store.default_sources()
    season_code = store.season_in(match["season"])
    home, away = match["home_team"], match["away_team"]

    long = _long_cached(store._stat(src.master), src)

    when = match.get("kickoff_utc") or match.get("match_date")
    before = pd.Timestamp(when) if when else pd.Timestamp.now(tz="UTC")
    if before.tzinfo is not None:
        before = before.tz_convert("UTC").tz_localize(None)
    # `date` in the master is the calendar day: everything strictly before the
    # match DAY, so a same-day earlier kickoff of the same team cannot exist
    # and a midnight-normalised date cannot let the match itself in.
    before = before.normalize()

    lam_h, lam_a = match.get("lambda_home"), match.get("lambda_away")
    prediction = None
    if with_prediction and lam_h is not None and lam_a is not None:
        prediction = distribution(float(lam_h), float(lam_a))

    form_home = team_form(long, home, before, "H")
    form_away = team_form(long, away, before, "A")
    return {
        "match": match,
        "team_stats": team_stats(match, form_home, form_away,
                                 store.read_stat_predictions(src), with_prediction),
        "form_home": form_home,
        "form_away": form_away,
        "absentees": _absentees(store.read_missing_round(src), season_code, home, away),
        "prediction": prediction,
        "context_note": CONTEXT_NOTE,
    }
