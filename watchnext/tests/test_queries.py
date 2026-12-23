"""Self-contained edge-case tests for the outstanding-episodes query.

Run: `python watchnext/tests/test_queries.py` (no deps, no live DB, no network).

Why this exists: the outstanding-episodes query has edge cases that would go wrong
silently — a wrong or stale list, no error. This builds a minimal fixture DB and
asserts the behaviors that matter.

What it can't catch is Yamtrack's schema moving underneath the query: the fixture
below is this file's own copy of that schema, so it stays as it is whatever a new
version does. watchnext/contract/ is the check for that.
"""

import os
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import queries
from harness import check, guard, summary

now = datetime.now(timezone.utc)
def ago(days): return (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
def ahead(days): return (now + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
TS = now.strftime("%Y-%m-%d %H:%M:%S")

# Minimal subset of Yamtrack's schema — only the columns the query touches.
SCHEMA = """
CREATE TABLE users_user (id INTEGER PRIMARY KEY, username TEXT);
CREATE TABLE app_item (id INTEGER PRIMARY KEY, media_type TEXT, title TEXT, image TEXT,
    season_number INTEGER, episode_number INTEGER, source TEXT, media_id TEXT);
CREATE TABLE app_tv (id INTEGER PRIMARY KEY, user_id INTEGER, status TEXT, item_id INTEGER);
CREATE TABLE app_season (id INTEGER PRIMARY KEY, status TEXT, user_id INTEGER,
    related_tv_id INTEGER, item_id INTEGER);
CREATE TABLE app_episode (id INTEGER PRIMARY KEY, related_season_id INTEGER, item_id INTEGER);
CREATE TABLE events_event (id INTEGER PRIMARY KEY, item_id INTEGER, datetime TEXT, content_number INTEGER);
"""


class Fixture:
    def __init__(self, db):
        self.db = db
        self.uid = db.execute("INSERT INTO users_user (username) VALUES ('me')").lastrowid

    def _item(self, mt, mid, title, season=None, ep=None):
        return self.db.execute(
            "INSERT INTO app_item (media_type,title,image,season_number,episode_number,source,media_id)"
            " VALUES (?,?,?,?,?,?,?)", (mt, title, "img", season, ep, "tmdb", mid)).lastrowid

    def show(self, mid, title, tv_status, seasons):
        """seasons = {season_no: (status, [(ep_no, air_or_None, watched_bool), ...])}"""
        tv_item = self._item("tv", mid, title)
        tv_id = self.db.execute(
            "INSERT INTO app_tv (user_id,status,item_id) VALUES (?,?,?)",
            (self.uid, tv_status, tv_item)).lastrowid
        for sno, (sstatus, eps) in seasons.items():
            s_item = self._item("season", mid, title, season=sno)
            s_id = self.db.execute(
                "INSERT INTO app_season (status,user_id,related_tv_id,item_id) VALUES (?,?,?,?)",
                (sstatus, self.uid, tv_id, s_item)).lastrowid
            for (eno, air, watched) in eps:
                if air is not None:
                    self.db.execute(
                        "INSERT INTO events_event (item_id,datetime,content_number) VALUES (?,?,?)",
                        (s_item, air, eno))
                if watched:
                    e_item = self._item("episode", mid, title, season=sno, ep=eno)
                    self.db.execute(
                        "INSERT INTO app_episode (related_season_id,item_id) VALUES (?,?)",
                        (s_id, e_item))
        self.db.commit()


def build(path):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    f = Fixture(db)
    # Gap: E1,E3 watched, E2 not, all aired -> earliest outstanding is E2 (not E4).
    f.show("gap", "Gap", "In progress", {1: ("In progress", [
        (1, ago(10), True), (2, ago(10), False), (3, ago(10), True),
        (4, ago(3), False), (5, ago(3), False)])})
    # Aired filter: E1 aired, E2 future -> only E1 counts.
    f.show("future", "Future", "In progress", {1: ("In progress", [
        (1, ago(3), False), (2, ahead(7), False)])})
    # Premiere badge on E1.
    f.show("prem", "Premiere", "In progress", {1: ("In progress", [(1, ago(3), False)])})
    # Status filter: none of these appear despite aired-unwatched episodes.
    for st in ("Paused", "Dropped", "Completed"):
        f.show(st.lower(), st, st, {1: (st, [(1, ago(3), False)])})
    # A newly-scheduled season of a show still being watched.
    f.show("planning", "Planning", "In progress", {4: ("Planning", [
        (1, ago(19), False), (2, ago(12), False), (3, ago(5), False),
        (4, ahead(2), False)])})
    # A show added to the watchlist and never started.
    f.show("unstarted", "Unstarted", "Planning", {1: ("Planning", [(1, ago(3), False)])})
    # A season scheduled after the show was dropped.
    f.show("redropped", "Redropped", "Dropped", {2: ("Planning", [(1, ago(3), False)])})
    # Ordering: earlier-airing next episode sorts first.
    f.show("late", "Late", "In progress", {1: ("In progress", [(1, ago(1), False)])})
    f.show("early", "Early", "In progress", {1: ("In progress", [(1, ago(9), False)])})
    # Multi-season: two in-progress seasons -> two cards.
    f.show("multi", "Multi", "In progress", {
        1: ("In progress", [(1, ago(9), False)]),
        2: ("In progress", [(1, ago(3), False)])})
    db.close()
    return f.uid


def main():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "fixture.sqlite3")
        uid = build(path)
        eps = queries.get_outstanding_episodes(path, uid)
        by = {e["show_title"]: e for e in eps}
        titles = [e["show_title"] for e in eps]

        g = by.get("Gap")
        check("gap: earliest outstanding is E2 (not E4)", g and g["episode_number"] == 2)
        check("gap: +N counts E2,E4,E5 => count 3", g and g["outstanding_count"] == 3)
        check("gap: E2 badged NEW", g and g["badge"] == "NEW")
        fut = by.get("Future")
        check("aired filter: only E1 (future E2 excluded)",
              fut and fut["episode_number"] == 1 and fut["outstanding_count"] == 1)
        check("premiere: E1 badged PREMIERE", by.get("Premiere", {}).get("badge") == "PREMIERE")
        for st in ("Paused", "Dropped", "Completed"):
            check(f"status filter: {st} excluded", st not in by)
        pl = by.get("Planning")
        check("status filter: Planning season included", pl is not None)
        check("planning: earliest aired episode is E1", pl and pl["episode_number"] == 1)
        check("planning: +N counts only aired E1-E3", pl and pl["outstanding_count"] == 3)
        check("planning: never-started show included", "Unstarted" in by)
        check("planning: season under a Dropped show excluded", "Redropped" not in by)
        if "Early" in titles and "Late" in titles:
            check("ordering: earlier-airing sorts first", titles.index("Early") < titles.index("Late"))
        else:
            check("ordering: both order shows present", False)
        check("multi-season: two cards", sum(t == "Multi" for t in titles) == 2)
        check("empty: no outstanding in an empty DB returns []",
              _empty_returns_empty())


def badge_upgrades():
    """The badge a card ends up with once TMDB's episode_type is known."""
    cases = [
        (("NEW", "finale", False), "FINALE"),
        (("NEW", "finale", True), "SERIES FINALE"),
        # The show response names the final episode on its own, so the stronger
        # badge stands even when the season fetch never said "finale".
        (("NEW", None, True), "SERIES FINALE"),
        (("NEW", "standard", True), "SERIES FINALE"),
        (("NEW", "standard", False), "NEW"),
        (("NEW", "mid_season", False), "NEW"),  # exists on TMDB; deliberately ignored
        (("NEW", None, False), "NEW"),          # no token: nothing is known
        (("PREMIERE", "finale", True), "PREMIERE"),  # one-episode season: premiere wins
        (("PREMIERE", None, True), "PREMIERE"),
        (("PREMIERE", "standard", False), "PREMIERE"),
    ]
    for (badge, episode_type, series_finale), want in cases:
        got = queries.upgrade_badge(badge, episode_type, series_finale)
        check(f"badge: {badge} + {episode_type!r} + series_finale={series_finale} -> {want}",
              got == want, got)


def mark_verification():
    """Reading a mark back out of the list, which is what stops a save that
    silently did nothing from being reported as success."""
    # One row per open season, each holding that season's next outstanding
    # episode — the shape get_outstanding_episodes returns.
    listed = [
        {"media_id": 97546, "season_number": 4, "episode_number": 4},
        {"media_id": 1396, "season_number": 1, "episode_number": 2},
    ]
    cases = [
        # The mark didn't take: the same episode is still the season's next one.
        ((97546, 4, 4), True, "unchanged row means the save was lost"),
        # It took: the row advanced to the following episode.
        ((97546, 4, 5), False, "advanced row means the save landed"),
        # It took and emptied the season, so the row is gone.
        ((99999, 1, 1), False, "a season that left the list is caught up"),
        # A different season of the same show must not answer for this one.
        ((97546, 3, 4), False, "another season of the same show is ignored"),
        # media_id arrives from the form as a string and from SQLite as an int.
        (("97546", 4, 4), True, "media_id compares across str and int"),
    ]
    for (media_id, season, episode), want, why in cases:
        got = queries.still_outstanding(listed, media_id, season, episode)
        check(f"verify: {why}", got == want, f"got {got}")


def already_watched():
    """The check that keeps a repeated tap from recording a second viewing."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "fixture.sqlite3")
        uid = build(path)  # "gap" S1: E1 and E3 watched, E2 not
        cases = [
            ((uid, "tmdb", "gap", 1, 1), True, "a watched episode"),
            ((uid, "tmdb", "gap", 1, 2), False, "an unwatched episode between two watched"),
            ((uid, "tmdb", "gap", 2, 1), False, "the same episode of another season"),
            ((uid, "tmdb", "early", 1, 1), False, "the same episode of another show"),
            ((uid, "manual", "gap", 1, 1), False, "the same id from another source"),
            ((uid + 1, "tmdb", "gap", 1, 1), False, "somebody else's viewing"),
        ]
        for args, want, why in cases:
            got = queries.is_watched(path, *args)
            check(f"watched: {why} -> {want}", got == want, f"got {got}")


def _empty_returns_empty():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "empty.sqlite3")
        db = sqlite3.connect(path)
        db.executescript(SCHEMA)
        uid = db.execute("INSERT INTO users_user (username) VALUES ('me')").lastrowid
        db.commit(); db.close()
        return queries.get_outstanding_episodes(path, uid) == []


if __name__ == "__main__":
    guard("main", main)
    guard("badge_upgrades", badge_upgrades)
    guard("mark_verification", mark_verification)
    guard("already_watched", already_watched)
    sys.exit(summary())
