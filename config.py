"""Configuration for the Yandex Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT           port the API listens on (default 8000)
    YANDEX_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                   (default: none, requests go out from your own connection).
                   The scraper reads the calls Yandex's own pages and apps make,
                   which answer without its captcha, so your own connection is
                   all it needs. Set a proxy only if your IP gets blocked.
    CACHE          0 fetches anew on every call (default 1: an answer is kept in memory for
                   a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

YANDEX_PROXY = os.environ.get("YANDEX_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
RETRY_BACKOFF = 2
YANDEX_EXIT = YANDEX_PROXY      # the exit every session leaves through: your proxy, or direct
YANDEX_FALLBACK_EXIT = None
