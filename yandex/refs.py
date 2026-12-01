"""Reference resolvers and the value tables for /yandex/*.

Every table maps the value a caller types to the token Yandex's own links
carry. Each token was sent to the site and its rows read (2026-12-01); a
value the site ignores or answers empty is left out (see the notes next to
each table).
"""
import re
from urllib.parse import urlsplit

# The Yandex hosts the search endpoints were proven on, with the region
# (Yandex's own region id, the `lr` param) used when the caller names none.
# Without a region the results follow the address the request leaves from,
# so two identical calls would differ whenever the exit changes.
DOMAINS = {
    "yandex.com": 84,        # United States
    "yandex.ru": 213,        # Moscow
    "yandex.com.tr": None,   # follows the address
}
DEFAULT_DOMAIN = "yandex.com"

# `how`: the web and video result order. best_match sends no param.
SORTS = {"best_match": "", "newest_first": "tm"}

# `within` on the web results. 1 (two weeks) and 2 (a month) answered 0 and
# 1 rows for "coffee", so they are not offered.
WEB_TIME_RANGES = {
    "past_day": "77",
    "past_3_months": "3",
    "past_6_months": "4",
    "past_year": "5",
    "past_2_years": "6",
}

# `within` on the video results.
VIDEO_TIME_RANGES = {"past_day": "77", "past_week": "9"}

# `duration` on the video results (under 10 minutes / 10 to 65 / longer, by
# the rows read). `hd=1` answered no rows and is not offered.
VIDEO_DURATIONS = ("short", "medium", "long")

# The image filters, in the order of the site's own filter bar.
IMAGE_SIZES = ("large", "medium", "small", "wallpaper")                 # isize
IMAGE_ORIENTATIONS = ("horizontal", "vertical", "square")               # iorient
IMAGE_TYPES = ("photo", "clipart", "lineart", "face", "demotivator")    # type
IMAGE_COLORS = ("color", "gray", "red", "green", "blue", "white", "black")   # icolor (the seven that were sent)
IMAGE_FILE_TYPES = {"jpg": "jpg", "png": "png", "gif": "gifan"}         # itype (gifan = animated GIF)
IMAGE_TIME_RANGES = {"past_week": "7D"}                                 # recent

# `uil` on the suggestions: the interface language. tr changes the list of
# an English text; ru answered the same list as en, for an English text and
# for a Russian one (2026-12-01), so it is not offered.
SUGGESTION_LANGUAGES = ("en", "tr")

_HOST = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")


def resolve_site(value):
    """'wikipedia.org', 'www.wikipedia.org' or a link of the site -> the
    host the `site` filter takes ('wikipedia.org'; a subdomain other than
    www is kept, since Yandex filters on it)."""
    text = str(value or "").strip().lower()
    if "://" in text or text.startswith("//"):
        text = urlsplit(text if "://" in text else "https:" + text).hostname or ""
    else:
        text = text.split("/", 1)[0].split("?", 1)[0]
    text = text.strip(".")
    if text.startswith("www."):
        text = text[4:]
    try:
        text = text.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("site must be a domain such as wikipedia.org, or a link of the site")
    if not _HOST.match(text):
        raise ValueError("site must be a domain such as wikipedia.org, or a link of the site")
    return text


def resolve_image(value):
    """A direct http(s) link of a picture, as it is. Yandex downloads the
    picture itself, so the link must be open to the public."""
    text = str(value or "").strip()
    if text.startswith("//"):
        text = "https:" + text
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname:
        raise ValueError("image must be a direct http(s) link of a picture, e.g. https://example.com/photo.jpg")
    if len(text) > 2000:
        raise ValueError("image link is too long (2000 characters at most)")
    return text


def region_for(domain, region):
    """The region id to send: the caller's, else the domain's default."""
    return region if region else DOMAINS.get(domain)
