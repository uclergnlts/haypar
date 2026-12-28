from apps.insights.services import handler

from . import matching, services
from . import media as store
from .models import Media


@handler("media.process")
def process_media(payload):
    media = Media.objects.filter(pk=payload["media_id"]).first()
    if media is not None:
        store.process(media)


@handler("listings.match")
def match(payload):
    matching.recompute(payload["listing_id"])


@handler("listings.expire")
def expire(payload):
    services.expire_due()
