"""Fills a throwaway Yamtrack database through Yamtrack's own models.

Runs inside the Yamtrack image, piped into `manage.py shell` by run.sh. Going
through the models is the point: a table or column renamed upstream is renamed
here too, so the query is tested against the schema Yamtrack really has.
check_query.py holds what Watch Next should make of these rows.

bulk_create throughout, because the models' own save() calls out to TMDB.
"""

from datetime import timedelta

from app.models import TV, Episode, Item, MediaTypes, Season, Sources, Status
from django.contrib.auth import get_user_model
from django.utils import timezone
from events.models import Event

NOW = timezone.now()
USER = get_user_model().objects.create_user(username="contract", password="contract")


def item(media_id, title, media_type, season=None, episode=None):
    return Item.objects.create(
        media_id=media_id,
        source=Sources.TMDB.value,
        media_type=media_type.value,
        title=title,
        image="https://example.com/poster.jpg",
        season_number=season,
        episode_number=episode,
    )


def show(media_id, title, tv_status, season_status, aired, watched=(), upcoming=0):
    """One show with one season: `aired` episodes out, a day apart and the last
    of them yesterday, then `upcoming` more from tomorrow on."""
    tv_item = item(media_id, title, MediaTypes.TV)
    TV.objects.bulk_create([TV(item=tv_item, user=USER, status=tv_status.value)])
    tv = TV.objects.get(item=tv_item)
    season_item = item(media_id, title, MediaTypes.SEASON, season=1)
    Season.objects.bulk_create(
        [Season(item=season_item, user=USER, related_tv=tv, status=season_status.value)]
    )
    season = Season.objects.get(item=season_item)
    days = [*range(-aired, 0), *range(1, upcoming + 1)]
    Event.objects.bulk_create(
        Event(item=season_item, content_number=number, datetime=NOW + timedelta(days=day))
        for number, day in enumerate(days, 1)
    )
    Episode.objects.bulk_create(
        Episode(
            item=item(media_id, title, MediaTypes.EPISODE, season=1, episode=number),
            related_season=season,
            end_date=NOW,
        )
        for number in watched
    )


show("1", "Gap", Status.IN_PROGRESS, Status.IN_PROGRESS, aired=4, watched=(1, 3), upcoming=2)
show("2", "New season", Status.IN_PROGRESS, Status.PLANNING, aired=1)
show("3", "Caught up", Status.IN_PROGRESS, Status.IN_PROGRESS, aired=2, watched=(1, 2))
show("4", "Paused", Status.PAUSED, Status.PAUSED, aired=2)
show("5", "Dropped", Status.DROPPED, Status.PLANNING, aired=2)
show("6", "Completed", Status.COMPLETED, Status.COMPLETED, aired=2)
