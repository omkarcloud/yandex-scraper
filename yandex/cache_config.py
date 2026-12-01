"""Cache TTL per /yandex/* endpoint (cache.py, keyed on the validated
params). Two identical Yandex searches already differ a little in their
order, so a cached page is as true as a fresh one for hours.
"""
from datetime import timedelta

# search: a result page moves with the news of the day for fresh queries
# and hardly at all for the rest; one hour serves both
SEARCH_CACHE = timedelta(hours=1)
# search with newest_first or past_day: the newest pages are the point
SEARCH_FRESH_CACHE = timedelta(minutes=10)
# images/search: the image index changes over days
IMAGES_CACHE = timedelta(hours=6)
# images/reverse-search: the pages holding a picture change over days, and
# every call makes Yandex download the picture again
REVERSE_CACHE = timedelta(hours=12)
# videos/search: new uploads show within hours on newest_first
VIDEOS_CACHE = timedelta(hours=1)
# search/suggestions: follow what people search for, day by day
SUGGESTIONS_CACHE = timedelta(hours=6)
