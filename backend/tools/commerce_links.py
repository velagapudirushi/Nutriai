from pydantic import HttpUrl

from backend.schemas.commerce import Channel
from backend.schemas.discovery import ExternalLink


def commerce_links(channel: Channel) -> list[ExternalLink]:
    if channel == "restaurant":
        return [
            ExternalLink(provider="swiggy_food", url=HttpUrl("https://www.swiggy.com/")),
            ExternalLink(provider="zomato", url=HttpUrl("https://www.zomato.com/")),
        ]
    if channel == "grocery":
        return [
            ExternalLink(provider="blinkit", url=HttpUrl("https://blinkit.com/")),
            ExternalLink(provider="swiggy_instamart", url=HttpUrl("https://www.swiggy.com/instamart")),
        ]
    raise ValueError("Unsupported commerce channel")
