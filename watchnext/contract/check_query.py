"""Runs Watch Next's queries on the database seed.py filled.

Run by run.sh: `python3 check_query.py <db>`. Stdlib-only, like the tests.
"""

import os
import sys

_WATCHNEXT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _WATCHNEXT)
sys.path.insert(0, os.path.join(_WATCHNEXT, "tests"))
import queries
from harness import check, run

DB = sys.argv[1]


def test_outstanding_list():
    user_id = queries.resolve_user_id(DB, None)
    got = [
        (e["show_title"], e["season_number"], e["episode_number"], e["outstanding_count"])
        for e in queries.get_outstanding_episodes(DB, user_id)
    ]
    # Gap's E2 aired three days ago and New season's E1 yesterday, hence the order.
    want = [("Gap", 1, 2, 2), ("New season", 1, 1, 1)]
    check("the list is what the seeded shows should give", got == want, str(got))


def test_card_fields():
    user_id = queries.resolve_user_id(DB, None)
    card = queries.get_outstanding_episodes(DB, user_id)[0]
    got = (card["media_id"], card["source"], card["show_image"])
    want = ("1", "tmdb", "https://example.com/poster.jpg")
    check("a card carries the show's id, source and poster", got == want, str(got))


def test_is_watched():
    user_id = queries.resolve_user_id(DB, None)
    got = [queries.is_watched(DB, user_id, "tmdb", "1", 1, n) for n in (1, 2, 3, 4)]
    check("watched episodes are recognised", got == [True, False, True, False], str(got))


def test_username():
    check("the sole user resolves", queries.resolve_username(DB, None) == "contract")


if __name__ == "__main__":
    sys.exit(run(dict(globals())))
