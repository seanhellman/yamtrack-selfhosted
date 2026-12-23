import sqlite3
from datetime import datetime, timezone
from typing import Optional

_OUTSTANDING_EPISODES_SQL = """
WITH open_seasons AS (
    SELECT
        s.id AS season_id,
        s.related_tv_id,
        s.item_id AS season_item_id,
        si.season_number
    FROM app_season s
    JOIN app_item si ON si.id = s.item_id
    JOIN app_tv tv ON tv.id = s.related_tv_id
    WHERE s.user_id = :user_id
      -- Planning counts too: reload_calendar creates a newly-scheduled season
      -- as Planning and nothing promotes it until an episode is watched, so
      -- In progress alone hides a returning show for the whole window it
      -- most needs to be visible. Paused/Dropped/Completed stay excluded.
      AND s.status IN ('In progress', 'Planning')
      -- ...but not a Planning season under a Dropped show. Dropping used to
      -- be enough on its own, since every season of a dropped show is itself
      -- Dropped; a season scheduled after the drop is not, and would put the
      -- show back on the list. In progress is left alone: a season already
      -- under way when the show was dropped behaves as it did before.
      AND NOT (s.status = 'Planning' AND tv.status = 'Dropped')
),
-- Episode-numbered Items only exist once an episode has actually been
-- watched (created lazily by Yamtrack's own episode_save). Air-date
-- schedule instead lives on Event rows attached to the *season's* Item,
-- with content_number standing in for the episode number.
watched_episode_numbers AS (
    SELECT
        we.related_season_id AS season_id,
        wi.episode_number
    FROM app_episode we
    JOIN app_item wi ON wi.id = we.item_id
),
outstanding_episodes AS (
    SELECT
        os.season_id,
        os.related_tv_id,
        os.season_number,
        ev.content_number AS episode_number,
        ev.datetime AS air_datetime,
        ROW_NUMBER() OVER (
            PARTITION BY os.season_id
            ORDER BY ev.content_number ASC
        ) AS rn,
        COUNT(*) OVER (PARTITION BY os.season_id) AS outstanding_count
    FROM open_seasons os
    JOIN events_event ev ON ev.item_id = os.season_item_id
    WHERE ev.content_number IS NOT NULL
      AND ev.datetime <= :now
      AND NOT EXISTS (
          SELECT 1 FROM watched_episode_numbers w
          WHERE w.season_id = os.season_id
            AND w.episode_number = ev.content_number
      )
)
SELECT
    tv_item.title AS show_title,
    tv_item.image AS show_image,
    tv_item.media_id AS media_id,
    tv_item.source AS source,
    oe.season_number,
    oe.episode_number,
    oe.outstanding_count
FROM outstanding_episodes oe
JOIN app_tv tv ON tv.id = oe.related_tv_id
JOIN app_item tv_item ON tv_item.id = tv.item_id
WHERE oe.rn = 1
ORDER BY oe.air_datetime ASC;
"""

# A row in app_episode is one viewing, so any row at all means watched.
_IS_WATCHED_SQL = """
SELECT 1
FROM app_episode we
JOIN app_season s ON s.id = we.related_season_id
JOIN app_item wi ON wi.id = we.item_id
WHERE s.user_id = :user_id
  AND wi.source = :source
  AND wi.media_id = :media_id
  AND wi.season_number = :season_number
  AND wi.episode_number = :episode_number
LIMIT 1;
"""

_SOLE_USER_SQL = "SELECT id, username FROM users_user"


def _connect(db_path: str) -> sqlite3.Connection:
    # Yamtrack's DB runs in WAL mode. A read-only (`mode=ro`) connection or a
    # read-only filesystem mount can't read a WAL database reliably: the reader
    # needs read/write access to the `-shm`/`-wal` sidecars to attach to the
    # write-ahead log, and only sees a consistent, current snapshot that way.
    # So open a normal read/write connection, then enforce read-only-ness at the
    # engine level with `PRAGMA query_only=ON` — SQLite rejects any write with
    # SQLITE_READONLY, while WAL read coordination still works.
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def resolve_user_id(db_path: str, username: Optional[str]) -> int:
    """Look up the target user. If username isn't configured, requires
    exactly one user to exist (the expected case for this single-user
    deployment) and picks it, to avoid silently guessing wrong."""
    conn = _connect(db_path)
    try:
        if username:
            row = conn.execute(
                "SELECT id FROM users_user WHERE username = ?", (username,)
            ).fetchone()
            if row is None:
                raise ValueError(f"No Yamtrack user found with username {username!r}")
            return row["id"]

        rows = conn.execute(_SOLE_USER_SQL).fetchall()
        if len(rows) != 1:
            usernames = ", ".join(r["username"] for r in rows)
            raise ValueError(
                "WATCHNEXT_USERNAME must be set when there isn't exactly one "
                f"Yamtrack user (found: {usernames or 'none'})"
            )
        return rows[0]["id"]
    finally:
        conn.close()


def resolve_username(db_path: str, username: Optional[str]) -> str:
    """Return the Yamtrack login username. If not configured, defaults to the
    sole user in the DB (the expected single-user case). Used by the mark-watched
    client so YAMTRACK_USERNAME can be left unset."""
    if username:
        return username
    conn = _connect(db_path)
    try:
        rows = conn.execute(_SOLE_USER_SQL).fetchall()
        if len(rows) != 1:
            names = ", ".join(r["username"] for r in rows)
            raise ValueError(
                "YAMTRACK_USERNAME must be set when there isn't exactly one "
                f"Yamtrack user (found: {names or 'none'})"
            )
        return rows[0]["username"]
    finally:
        conn.close()


def upgrade_badge(badge: str, episode_type: Optional[str], series_finale: bool) -> str:
    """The badge to show once TMDB has been asked about the episode.
    series_finale is whether it is the last episode the show will ever air."""
    # Only NEW is upgraded, so PREMIERE wins the one-episode season where the
    # same episode is both. Letting FINALE win there would make that card's
    # badge depend on whether TMDB answered — with no token it reads PREMIERE.
    # ("mid_season" exists on TMDB too, and is deliberately ignored.)
    if badge != "NEW":
        return badge
    # SERIES FINALE deliberately doesn't also require episode_type == "finale":
    # a failed season fetch would then silently cost the stronger label.
    if series_finale:
        return "SERIES FINALE"
    if episode_type == "finale":
        return "FINALE"
    return badge


def still_outstanding(episodes: list[dict], media_id, season_number: int,
                      episode_number: int) -> bool:
    """Whether an episode just marked watched is still in the outstanding list.

    The list holds one row per open season, carrying that season's next
    outstanding episode, so a mark that landed either advances that number or
    drops the row.
    """
    for ep in episodes:
        if str(ep["media_id"]) == str(media_id) and ep["season_number"] == season_number:
            return ep["episode_number"] == episode_number
    return False


def is_watched(db_path: str, user_id: int, source: str, media_id,
               season_number: int, episode_number: int) -> bool:
    """Whether the user already has a viewing of this episode recorded."""
    conn = _connect(db_path)
    try:
        row = conn.execute(
            _IS_WATCHED_SQL,
            {
                "user_id": user_id,
                "source": source,
                "media_id": str(media_id),
                "season_number": season_number,
                "episode_number": episode_number,
            },
        ).fetchone()
    finally:
        conn.close()
    return row is not None


def get_outstanding_episodes(db_path: str, user_id: int) -> list[dict]:
    conn = _connect(db_path)
    try:
        # Match the DB's stored datetime format exactly ("YYYY-MM-DD HH:MM:SS",
        # naive UTC — Django stores timezone-aware datetimes as naive UTC in
        # SQLite) so the string comparison in the query is unambiguous.
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        rows = conn.execute(
            _OUTSTANDING_EPISODES_SQL,
            {"user_id": user_id, "now": now},
        ).fetchall()
    finally:
        conn.close()

    episodes = []
    for row in rows:
        episodes.append(
            {
                "show_title": row["show_title"],
                "show_image": row["show_image"],
                "media_id": row["media_id"],
                "source": row["source"],
                "season_number": row["season_number"],
                "episode_number": row["episode_number"],
                "outstanding_count": row["outstanding_count"],
                "badge": "PREMIERE" if row["episode_number"] == 1 else "NEW",
                # Both filled in by the TMDB lookup; nothing in the DB records
                # either. Always present so the JSON the client patches from
                # carries the key even when the lookup is off.
                "episode_title": None,
                "platform": None,
            }
        )
    return episodes
