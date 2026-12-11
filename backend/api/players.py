"""
Top scorers and assist leaders, from Understat's shots.

A FACT, LIKE THE TABLE. Goals and assists already happened; nothing here is a
prediction. It sits on the season screen next to the table for the same reason
the table does.

WHY UNDERSTAT AND NOT FBREF. `fbref_player_season` has goals and assists per
player, but the ingestion that writes it lags weeks behind (three matchdays on
24 October 2026), while `understat_shots` is refreshed with the shots stage.
Checked on 2024/25: 936 goals on both sources, and the 80 penalties match too.

THREE THINGS ABOUT THE SOURCE THAT ARE EASY TO GET WRONG
  * Own goals are shots with `result == "Own Goal"`, credited to the player
    who scored them. They are not his goals and are excluded.
  * Penalties have a NULL `situation`, not "Penalty" — the 601 rows with null
    situation all have xG 0.7613, Understat's penalty value.
  * An assist is the `assist_player` of a goal: the last pass before it.
    Understat records it on 70% of goals, the rest are unassisted or from set
    pieces taken directly. It may differ by one or two from the official
    league count, which also credits won penalties in some seasons.

Team names go through `manual/team_name_map.json`, the same map the results
chain uses: Understat writes "AC Milan" and "Parma Calcio 1913".

TWO SOURCES, THE ONE THAT IS UP TO DATE WINS. Understat went down on 31
October 2026 ("We will come back soon" on the whole site) and on 11 December
the scorers were stuck at 9 rounds out of 14, with nothing on the page saying
so. ESPN (`ingest --stage scorers`) has goals, assists, penalties and own
goals per player and match, but no xG: so Understat is preferred whenever it
covers at least as many matches, and ESPN is used only when it is ahead. The
payload names the source and the match count, and `xg`/`xa`/`key_passes` are
null with ESPN — a missing number, not a zero. ESPN's assist is the data
provider's, so it too can differ by one or two from Understat's.

READ ONLY. Reads through `store.read_shots` and `store.read_espn_scorers`,
writes nothing.
"""

from __future__ import annotations

import logging
from functools import lru_cache

import pandas as pd

from goalmodel import config

from . import store

log = logging.getLogger("api.players")

COLUMNS = ["league", "season", "game_id", "team", "player", "assist_player", "xg",
           "situation", "result"]


@lru_cache(maxsize=2)
def _shots(stat: tuple, src: store.Sources) -> pd.DataFrame:
    """`stat` is only the cache key: a new file, a new entry."""
    from goalmodel import normalize as nz

    df = store.read_shots(COLUMNS, src)
    if df is None:
        return pd.DataFrame(columns=COLUMNS)
    df = df[df["league"].isin(config.LEAGUES_PRODUZIONE)].copy()
    mapping = nz.load_name_map()
    df["team"] = nz.clean_name(df["team"]).map(lambda x: mapping.get(x, x))
    df["season"] = df["season"].astype(str)
    return df.reset_index(drop=True)


def _ranked(frame: pd.DataFrame, value: str, limit: int) -> list[dict]:
    """Ordered by `value`; equal values share a position, as in a league table."""
    frame = frame.sort_values([value, "player"], ascending=[False, True]).head(limit)
    rows = []
    for row in frame.to_dict("records"):
        row["position"] = 1 + int((frame[value] > row[value]).sum())
        rows.append(row)
    return rows


def _understat_tables(code: str, src: store.Sources) -> tuple | None:
    """(matches, scorers, assists) from Understat's shots, or `None`."""
    path = src.understat_shots
    if not store._data_exists(path):
        return None
    shots = _shots(store._stat(path), src)
    shots = shots[shots["season"] == code]
    if shots.empty:
        return None

    goals = shots[shots["result"] == "Goal"]
    scorers = (
        goals.assign(penalty=goals["situation"].isna())
        .groupby(["player", "team"], as_index=False)
        .agg(goals=("result", "size"), penalties=("penalty", "sum"))
    )
    # xG over every shot, not only goals: it is what says whether the tally
    # is finishing or volume.
    xg = shots.groupby(["player", "team"], as_index=False).agg(
        shots=("result", "size"), xg=("xg", "sum"))
    scorers = scorers.merge(xg, on=["player", "team"], how="left", validate="1:1")
    scorers["penalties"] = scorers["penalties"].astype(int)
    scorers["xg"] = scorers["xg"].astype(float).round(2)

    assisted = shots[shots["assist_player"].notna()]
    assists = (
        assisted[assisted["result"] == "Goal"]
        .groupby(["assist_player", "team"], as_index=False)
        .agg(assists=("result", "size"))
    )
    # xA: the xG of every shot the player set up, scored or not.
    xa = assisted.groupby(["assist_player", "team"], as_index=False).agg(
        key_passes=("result", "size"), xa=("xg", "sum"))
    assists = assists.merge(xa, on=["assist_player", "team"], how="left", validate="1:1")
    assists = assists.rename(columns={"assist_player": "player"})
    assists["xa"] = assists["xa"].astype(float).round(2)
    return int(shots["game_id"].nunique()), scorers, assists


@lru_cache(maxsize=2)
def _espn(stat: tuple, src: store.Sources) -> pd.DataFrame:
    """`stat` is only the cache key, as in `_shots`."""
    from goalmodel import normalize as nz

    df = store.read_espn_scorers(src)
    if df is None:
        return pd.DataFrame()
    df = df[df["league"].isin(config.LEAGUES_PRODUZIONE)].copy()
    mapping = nz.load_name_map()
    df["team"] = nz.clean_name(df["team"]).map(lambda x: mapping.get(x, x))
    df["season"] = df["season"].astype(str)
    return df.reset_index(drop=True)


def _espn_tables(code: str, src: store.Sources) -> tuple | None:
    """(matches, scorers, assists) from ESPN's match sheets, or `None`."""
    path = src.espn_scorers
    if not store._data_exists(path):
        return None
    rows = _espn(store._stat(path), src)
    if rows.empty:
        return None
    rows = rows[rows["season"] == code]
    if rows.empty:
        return None

    # Own goals are their own column on ESPN: `goals` never contains them.
    per_player = rows.groupby(["player", "team"], as_index=False).agg(
        goals=("goals", "sum"), penalties=("penalties", "sum"),
        shots=("shots", "sum"), assists=("assists", "sum"))
    for col in ("goals", "penalties", "shots", "assists"):
        per_player[col] = per_player[col].astype(int)
    scorers = per_player.loc[per_player["goals"] > 0,
                             ["player", "team", "goals", "penalties", "shots"]].copy()
    scorers["xg"] = None
    assists = per_player.loc[per_player["assists"] > 0, ["player", "team", "assists"]].copy()
    assists["key_passes"] = None
    assists["xa"] = None
    return int(rows["game_id"].nunique()), scorers, assists


def leaders(season: str, limit: int = 10, src: store.Sources | None = None) -> dict | None:
    """Scorers and assist men of the season. `None` if no source has the season."""
    src = src or store.default_sources()
    code = store.season_in(season)
    candidates = {
        name: tables
        for name, tables in (("Understat", _understat_tables(code, src)),
                             ("ESPN", _espn_tables(code, src)))
        if tables is not None
    }
    if not candidates:
        log.warning("no scorers for %s: run 'goalmodel ingest --stage shots' "
                    "or '--stage scorers'", season)
        return None
    # On a tie Understat wins, because it carries xG and xA: `max` keeps the
    # first maximum, and Understat is first.
    source = max(candidates, key=lambda name: candidates[name][0])
    matches, scorers, assists = candidates[source]
    if source != "Understat" and "Understat" in candidates:
        log.info("scorers from %s: %d matches against Understat's %d",
                 source, matches, candidates["Understat"][0])

    return {
        "season": store.season_out(code),
        "matches": matches,
        "source": source,
        "scorers": _ranked(scorers, "goals", limit),
        "assists": _ranked(assists, "assists", limit),
    }
