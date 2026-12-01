"""The /yandex/* endpoint functions (route_glue's route_table calls them
with the schema's loaded kwargs). Each answer is cached here
(cache.cached_call) on its validated params.

search reads the search report, which carries the result rows and the
blocks of the result page in one call. When Yandex refuses the report on
every try, the plain rows (jsonproxy) are served instead: the same
results, without the blocks.
"""
import logging

from cache import cached_call
from yandex import cache_config as ttl
from yandex import parsers, refs
from yandex.fetch import (IMAGES_PAGE_SIZE, JSONPROXY_LAST_PAGE, SIMILAR_PAGE_SIZE, VIDEOS_PAGE_SIZE, WEB_PAGE_SIZE,
                          YandexNotFound, YandexUpstreamError, fetch_images, fetch_jsonproxy, fetch_report,
                          fetch_reverse, fetch_suggestions, fetch_videos, web_params)

log = logging.getLogger("yandex")

_SORT_NAMES = {token: name for name, token in refs.SORTS.items()}


def _pagination(page, per_page, has_next):
    """Yandex publishes no dependable total (its "found" count swings
    between 2 thousand and 85 thousand for one query), so a page says only
    whether another follows."""
    return {"page": page, "items_per_page": per_page, "total_pages": None, "total_count": None, "has_next": has_next}


# ---- search --------------------------------------------------------------------------

def _search(query, page, domain, region, sort_by, time_range, site, safe_search, autocorrect):
    region = refs.region_for(domain, region)
    params = web_params(query, page, region, sort_by, time_range, site, safe_search, autocorrect)
    try:
        parsed = parsers.parse_report(fetch_report(domain, params), page)
        has_next = bool(parsed["results"]) and page < JSONPROXY_LAST_PAGE
    except YandexUpstreamError as e:
        log.warning("yandex: the search report failed (%s); serving the plain rows", e)
        raw = fetch_jsonproxy(domain, params)
        parsed = parsers.parse_jsonproxy(raw, page) if raw else parsers.parse_jsonproxy({}, page)
        last_page = parsed.pop("last_page", None)
        has_next = bool(parsed["results"]) and page < (last_page or JSONPROXY_LAST_PAGE)
    parsed.pop("last_page", None)
    return {
        "search_query": query,
        "corrected_query": parsed.pop("corrected_query"),
        "domain": domain,
        "region_id": region,
        "sort_by": _SORT_NAMES.get(sort_by or "", "best_match"),
        **parsed,
        "pagination": _pagination(page, WEB_PAGE_SIZE, has_next),
    }


def search(query, page=1, domain=refs.DEFAULT_DOMAIN, region=None, sort_by="", time_range=None, site=None,
           safe_search=False, autocorrect=True):
    """One page of Yandex's web results with the blocks of the result page."""
    data = {"query": query, "page": page, "domain": domain, "region": region, "sort_by": sort_by or "",
            "time_range": time_range, "site": site, "safe_search": bool(safe_search), "autocorrect": bool(autocorrect)}
    fresh = bool(sort_by) or time_range == refs.WEB_TIME_RANGES["past_day"]
    return cached_call("yandex.search", data, _search, ttl.SEARCH_FRESH_CACHE if fresh else ttl.SEARCH_CACHE)


# ---- images --------------------------------------------------------------------------

def _page(parse, text):
    """parse(text). A page the parser cannot read is the site's failure, not
    the caller's: route_glue answers a bare ValueError with HTTP 400."""
    try:
        return parse(text)
    except ValueError as e:
        raise YandexUpstreamError(str(e))


def _images_search(query, page, size, orientation, type, color, file_type, time_range, site):
    text = fetch_images(query, page, size, orientation, type, color, file_type, time_range, site)
    parsed = _page(parsers.parse_images_page, text) if text else {"corrected_query": None, "images": [], "has_next": False}
    has_next = parsed.pop("has_next")
    parsed["images"] = [{"rank": (page - 1) * IMAGES_PAGE_SIZE + offset + 1, **image}
                        for offset, image in enumerate(parsed["images"])]
    return {"search_query": query, **parsed, "pagination": _pagination(page, IMAGES_PAGE_SIZE, has_next)}


def images_search(query, page=1, size=None, orientation=None, type=None, color=None, file_type=None,
                  time_range=None, site=None):
    """One page of Yandex's image results."""
    data = {"query": query, "page": page, "size": size, "orientation": orientation, "type": type, "color": color,
            "file_type": file_type, "time_range": time_range, "site": site}
    return cached_call("yandex.images_search", data, _images_search, ttl.IMAGES_CACHE)


def _images_reverse_search(image, page):
    text = fetch_reverse(image, page)
    if not text:        # a page far past the end
        return {"image": image, "yandex_link": None, "tags": [], "text": None, "pages": [], "similar_images": [],
                "other_sizes": [], "pagination": _pagination(page, SIMILAR_PAGE_SIZE, False)}
    parsed = _page(parsers.parse_reverse_page, text)
    if parsed.pop("is_unreadable"):
        raise YandexNotFound("Yandex could not read a picture at this link: give a direct, public link of an image file")
    has_next = parsed.pop("has_next")
    return {"image": image, **parsed, "pagination": _pagination(page, SIMILAR_PAGE_SIZE, has_next)}


def images_reverse_search(image, page=1):
    """Search by picture: the web pages holding it, the similar pictures,
    Yandex's tags for it and the other sizes it was found in."""
    return cached_call("yandex.images_reverse_search", {"image": image, "page": page}, _images_reverse_search,
                       ttl.REVERSE_CACHE)


# ---- videos --------------------------------------------------------------------------

def _videos_search(query, page, duration, time_range, sort_by):
    raw = fetch_videos(refs.DEFAULT_DOMAIN, query, page, duration, time_range, sort_by)
    parsed = parsers.parse_videos(raw) if raw else {"corrected_query": None, "videos": [], "has_next": False}
    has_next = parsed.pop("has_next")
    parsed["videos"] = [{"rank": (page - 1) * VIDEOS_PAGE_SIZE + offset + 1, **video}
                        for offset, video in enumerate(parsed["videos"])]
    return {"search_query": query, **parsed, "pagination": _pagination(page, VIDEOS_PAGE_SIZE, has_next)}


def videos_search(query, page=1, duration=None, time_range=None, sort_by=""):
    """One page of Yandex's video results."""
    data = {"query": query, "page": page, "duration": duration, "time_range": time_range, "sort_by": sort_by or ""}
    return cached_call("yandex.videos_search", data, _videos_search, ttl.VIDEOS_CACHE)


# ---- suggestions ---------------------------------------------------------------------

def _search_suggestions(query, limit, region, language):
    texts = parsers.parse_suggestions(fetch_suggestions(query, limit, region, language))[:limit]
    return {"query": query, "suggestions": [{"rank": i + 1, "suggestion": text} for i, text in enumerate(texts)]}


def search_suggestions(query, limit=10, region=None, language="en"):
    """What Yandex's search box suggests for a text typed so far."""
    data = {"query": query, "limit": limit, "region": region or refs.DOMAINS[refs.DEFAULT_DOMAIN], "language": language}
    return cached_call("yandex.search_suggestions", data, _search_suggestions, ttl.SUGGESTIONS_CACHE)
