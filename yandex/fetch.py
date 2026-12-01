"""Yandex transport: plain curl_cffi with chrome TLS. No browser, no login,
no cookie and no token: every call below answers a first-time visitor.

The public result page (yandex.com/search/) is behind Yandex's own captcha
(a JavaScript check, then an "I'm not a robot" checkbox) for every new
visitor, and so is page 2 of the images page. The calls used here are the
ones that answer without it (measured 2026-12-01):

  web results   GET /search/report_alice?text&lr&p&how&within&site&family&noreask
                the search report as JSON: the result rows with their
                snippets, sitelinks and dates, and the blocks of the page
                (knowledge panel, images, videos, places, related searches,
                the spelling fix). 0.6 to 1.1 MB a call. `p` is 0-based, 10
                rows a page.
                GET /search/jsonproxy (same params)
                the result rows alone, 20 KB. The fallback when the report
                is refused. Pages 0 to 24; page 25 answers 404.
  images        GET /images/app/search?text&p&isize&iorient&type&icolor&itype&recent&site
                the images page as the Yandex app loads it; its rows sit in
                a data-state attribute. 30 a page, `p` 0-based. The same
                page without /app answers page 0 only (page 1 is the
                captcha). A page far past the end answers 404.
  by image      GET /images/app/search?rpt=imageview&url=<picture>&cbir_page=similar&p
                the same page for a picture: the web pages holding it and
                the similar pictures, both paged by `p`.
  videos        GET /video/search?text&p&format=json&request={"blocks":[{"block":"video-app","params":{}}]}
                the video page's own JSON call. 20 a page; past the end 404
                with the body `null`.
  suggestions   GET /suggest/suggest-ya.cgi?part&n&lr&uil&srv=serp_com_desktop&...
                the search box's call. n above 30 was refused (50: 403).

A refusal comes with HTTP 200: a redirect to /showcaptcha or
/showcaptchafast, or {"type": "captcha"} where JSON was asked. All of them
are YandexBlocked.

Egress: the exit config.YANDEX_EXIT names (the server's own address in
production), one session per request thread. A retryable failure drops the
session; the last try of a call rides config.YANDEX_FALLBACK_EXIT, and that
session is dropped after the call so the next one starts on the first exit
again.

Failure taxonomy (scraper_errors, mapped to HTTP by route_glue):
  YandexUpstreamError  transport failure / 5xx / unexpected body   retryable
  YandexBlocked        the captcha, 403 / 429                       retryable
  YandexBadRequest     the site rejected the parameters (400)       never retried
  YandexNotFound       a page that does not exist                   never retried
"""
import json
import threading
from urllib.parse import quote_plus

import config
import egress
from scraper_errors import BadRequest, Blocked, NotFound, UpstreamError
from scraper_utils import retry, sessions

IMPERSONATE = "chrome"
JSON_TIMEOUT = 30
PAGE_TIMEOUT = 40

WEB_PAGE_SIZE = 10
JSONPROXY_LAST_PAGE = 25        # the site's own pager ends there (page 26 answers 404)
IMAGES_PAGE_SIZE = 30
SIMILAR_PAGE_SIZE = 40
VIDEOS_PAGE_SIZE = 20
MAX_SUGGESTIONS = 30            # 30 came back in full, 50 answered 403

# What the browser sent for the images page (a navigation typed into the
# address bar): samples/pages/2-images_search_b8a8a7.html.request.json.
PAGE_HEADERS = {
    "accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/jxl,image/avif,image/webp,"
               "image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "priority": "u=0, i",
    "sec-fetch-dest": "document",
    "sec-fetch-mode": "navigate",
    "sec-fetch-site": "none",
    "sec-fetch-user": "?1",
    "upgrade-insecure-requests": "1",
}

# What the video page sent with its own JSON call
# (samples/calls/p3-09-yandex_video_search.request.json). The report, the
# jsonproxy and the suggestion calls are made by no page, so they take the
# headers of this one, the nearest call a page does make. The referer is
# added per call (_json_headers).
JSON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "cache-control": "no-cache",
    "device-memory": "32",
    "downlink": "1.5",
    "dpr": "1",
    "ect": "4g",
    "expires": "0",
    "pragma": "no-cache",
    "priority": "u=1, i",
    "rtt": "200",
    "sec-ch-viewport-height": "900",
    "sec-ch-viewport-width": "1366",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-origin",
    "viewport-width": "1366",
}

VIDEO_REQUEST = '{"blocks":[{"block":"video-app","params":{}}]}'

# The search box's own params (the suggestConfig of the result page), with
# `part`, `n`, `lr` and `uil` set per call.
SUGGEST_PARAMS = {
    "srv": "serp_com_desktop", "latin": "1", "nl": "1", "v": "4", "portal": "1", "fact": "1", "icon": "1",
    "hl": "1", "nav_favicon": "1", "nav_text": "1", "verified_nav": "1", "history": "1",
    "rich_nav_count_enrich": "5", "rich_nav_count": "3", "rich_nav": "1", "platform": "desktop",
}

_CAPTCHA_PATHS = ("/showcaptcha", "/checkcaptcha")
_CAPTCHA_MARKS = ('"type":"captcha"', '"type": "captcha"', '"type":"js-challenge"', '"type": "js-challenge"',
                  "tmgrdfrend-form", "checkbox-captcha-form")


class YandexUpstreamError(UpstreamError):
    """Transport failure, 5xx or an unexpected payload: retryable."""


class YandexBlocked(YandexUpstreamError, Blocked):
    """Yandex's captcha in place of the answer, or 403 / 429: retryable."""


class YandexBadRequest(BadRequest):
    """The site rejected the parameters (HTTP 400): never retried."""


class YandexNotFound(NotFound):
    """The page does not exist (a page far past the end): never retried."""


# ---- sessions ------------------------------------------------------------------------

# One curl session per request thread (a curl handle must not be shared
# across threads). The calls are stateless: no cookie or token is carried.
_local = threading.local()


def _exit():
    """The exit of the session being built: the fallback on a call's last try."""
    if getattr(_local, "fallback", False) and config.YANDEX_FALLBACK_EXIT:
        return config.YANDEX_FALLBACK_EXIT
    return config.YANDEX_EXIT


def _session():
    def build():
        _local.on_fallback = _exit() != config.YANDEX_EXIT
        return egress.exit_session(_exit(), impersonate=IMPERSONATE)
    return sessions.thread_session(_local, build)


def _drop_session():
    """Close the thread's session so the retry rides a fresh connection / exit."""
    sessions.drop(_local)


def _retrying(fn):
    """fn() under the shared retry policy: only YandexUpstreamError (the
    captcha included) is retried, the last try on the fallback exit.
    NotFound and BadRequest surface at once."""
    try:
        return retry.run_flagged(fn, config, YandexUpstreamError, lambda e: _drop_session(), _local,
                                 flag="fallback")
    finally:
        if getattr(_local, "on_fallback", False):       # the fallback serves one call, not the thread
            _drop_session()
            _local.on_fallback = False


# ---- one request ---------------------------------------------------------------------

def is_captcha(url, text):
    """True for Yandex's refusal: the address it ended on, or the body."""
    if any(mark in (url or "") for mark in _CAPTCHA_PATHS):
        return True
    head = (text or "")[:6000]
    return any(mark in head for mark in _CAPTCHA_MARKS)


def _get(url, params, headers, label, timeout, missing=None):
    """GET -> the response of a 200. A captcha -> YandexBlocked. A 404
    answers `missing` when one is given (a page past the end), else
    YandexNotFound."""
    def once():
        try:
            resp = _session().get(url, params=params, headers=headers, timeout=timeout)
        except Exception as e:
            raise YandexUpstreamError(f"request failed for {label}: {type(e).__name__}: {e}")
        status = resp.status_code
        if status == 404:
            if missing is not None:
                return missing
            raise YandexNotFound(f"{label} not found")
        if status == 400:
            raise YandexBadRequest(f"Yandex rejected {label}")
        if status in (401, 403, 429):
            raise YandexBlocked(f"HTTP {status} for {label}")
        if status != 200:
            raise YandexUpstreamError(f"HTTP {status} for {label}")
        if is_captcha(str(resp.url), resp.text):
            raise YandexBlocked(f"Yandex asked for its captcha on {label}")
        return resp
    return _retrying(once)


def _json_headers(domain, query):
    """JSON_HEADERS with the referer of the page that sends such a call."""
    return {**JSON_HEADERS, "referer": f"https://{domain}/video/search?text={quote_plus(query or '')}"}


def _decoded(resp, label, kind=dict):
    try:
        payload = json.loads(resp.text)
    except ValueError:
        raise YandexBlocked(f"non-JSON answer for {label}: {resp.text[:120]!r}")
    if not isinstance(payload, kind):
        raise YandexUpstreamError(f"unexpected payload for {label}: {resp.text[:120]!r}")
    return payload


def _clean(params):
    return {key: value for key, value in params.items() if value not in (None, "")}


# ---- web results ---------------------------------------------------------------------

def web_params(query, page=1, region=None, sort=None, time_range=None, site=None, safe_search=False,
               autocorrect=True):
    """The query string both web calls take (page is 1-based here)."""
    return _clean({
        "text": query,
        "lr": region,
        "p": page - 1 if page and page > 1 else None,
        "how": sort,
        "within": time_range,
        "site": site,
        "family": "yes" if safe_search else None,
        "noreask": None if autocorrect else "1",
    })


def fetch_report(domain, params):
    """The search report of one result page, decoded."""
    label = f"the search report of {params.get('text')!r}"
    resp = _get(f"https://{domain}/search/report_alice", params, _json_headers(domain, params.get("text")),
                label, JSON_TIMEOUT)
    payload = _decoded(resp, label)
    if not isinstance(payload.get("report"), dict):
        raise YandexUpstreamError(f"{label} carries no report: {resp.text[:120]!r}")
    return payload


def fetch_jsonproxy(domain, params):
    """The result rows of one page, decoded. None past the site's last page."""
    label = f"the results of {params.get('text')!r}"
    resp = _get(f"https://{domain}/search/jsonproxy", params, _json_headers(domain, params.get("text")),
                label, JSON_TIMEOUT, missing=False)
    if resp is False:
        return None
    payload = _decoded(resp, label)
    if not isinstance(payload.get("docs"), list):
        raise YandexUpstreamError(f"{label} carries no docs: {resp.text[:120]!r}")
    return payload


# ---- images --------------------------------------------------------------------------

def _images_page(params, label):
    """The app's images page -> its HTML. None for a page far past the end."""
    resp = _get("https://yandex.com/images/app/search", params, PAGE_HEADERS, label, PAGE_TIMEOUT, missing=False)
    if resp is False:
        return None
    if "data-state=" not in resp.text:
        raise YandexUpstreamError(f"{label} carries no data: {resp.text[:120]!r}")
    return resp.text


def fetch_images(query, page=1, size=None, orientation=None, kind=None, color=None, file_type=None,
                 time_range=None, site=None):
    """One page of the image results (page is 1-based here)."""
    params = _clean({"text": query, "p": page - 1 if page > 1 else None, "isize": size, "iorient": orientation,
                     "type": kind, "icolor": color, "itype": file_type, "recent": time_range, "site": site})
    return _images_page(params, f"the images of {query!r}")


def fetch_reverse(image, page=1):
    """One page of the search by picture: the pages holding it and the
    similar pictures (page is 1-based here)."""
    params = _clean({"rpt": "imageview", "url": image, "cbir_page": "similar", "p": page - 1 if page > 1 else None})
    return _images_page(params, f"the search by the picture {image[:80]!r}")


# ---- videos --------------------------------------------------------------------------

def fetch_videos(domain, query, page=1, duration=None, time_range=None, sort=None):
    """One page of the video results, decoded. None past the end."""
    params = _clean({"text": query, "format": "json", "p": page - 1, "request": VIDEO_REQUEST,
                     "duration": duration, "within": time_range, "how": sort})
    label = f"the videos of {query!r}"
    resp = _get(f"https://{domain}/video/search", params, _json_headers(domain, query), label, JSON_TIMEOUT,
                missing=False)
    if resp is False:
        return None
    payload = _decoded(resp, label)
    if not isinstance(payload.get("results"), dict):
        raise YandexUpstreamError(f"{label} carries no results: {resp.text[:120]!r}")
    return payload


# ---- suggestions ---------------------------------------------------------------------

def fetch_suggestions(query, limit=10, region=None, language="en"):
    """The search box's suggestions for a text, decoded: [text, [rows], {...}]."""
    params = _clean({**SUGGEST_PARAMS, "part": query, "n": min(limit, MAX_SUGGESTIONS), "lr": region, "uil": language})
    label = f"the suggestions of {query!r}"
    resp = _get("https://yandex.com/suggest/suggest-ya.cgi", params, _json_headers("yandex.com", query), label,
                JSON_TIMEOUT)
    return _decoded(resp, label, kind=list)
