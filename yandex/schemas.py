"""Marshmallow request schemas for every /yandex/* route.

ONE param per input (never a sibling `url` / `id` pair):

    query    the search text, as typed into Yandex
    site     a domain (wikipedia.org) OR a link of the site: results from it only
    image    a direct link of a picture, for the search by picture
    region   Yandex's own region id (84 the United States, 213 Moscow,
             10393 London): where the search is made from

Limits are the ones the site was seen to serve (2026-12-01): 25 pages of
web results, 30 images a page, 20 videos a page, 30 suggestions.
"""
from schema_fields import BaseSchema, ChoiceField, Flag, LimitField, PageField, PositiveInt, QueryField, RefField
from yandex import refs

MAX_QUERY = 400             # Yandex's own search box takes far more; a result page needs no more
MAX_WEB_PAGE = 25           # the site's own pager ends at page 25
MAX_IMAGES_PAGE = 50        # "golden retriever puppy" ended on page 29; page 50 answered an empty page
MAX_REVERSE_PAGE = 30       # page 30 answered in full; page 50 does not exist
MAX_VIDEOS_PAGE = 50        # page 31 answered in full, page 50 an empty page
MAX_SUGGESTIONS = 30        # 30 came back in full; 50 was refused


class SiteField(RefField):
    resolver = staticmethod(refs.resolve_site)


class ImageField(RefField):
    resolver = staticmethod(refs.resolve_image)


def _query():
    return QueryField(max_length=MAX_QUERY, metadata={"description": "the search text, as typed into Yandex (its operators work: \"exact phrase\", -word, site:)"})


def _site():
    return SiteField(required=False, load_default=None,
                     metadata={"description": "results from one site only: a domain (wikipedia.org) or a link of the site"})


class SearchSchema(BaseSchema):
    query = _query()
    page = PageField(max_page=MAX_WEB_PAGE, metadata={"description": f"result page, 10 results each (1 to {MAX_WEB_PAGE})"})
    domain = ChoiceField(list(refs.DOMAINS), load_default=refs.DEFAULT_DOMAIN,
                         metadata={"description": "the Yandex site to search on: yandex.com (default, international), yandex.ru (Russia) or yandex.com.tr (Türkiye)"})
    region = PositiveInt(metadata={"description": "Yandex region id the search is made from (84 United States, 213 Moscow, 10393 London); default 84 on yandex.com and 213 on yandex.ru"})
    sort_by = ChoiceField(refs.SORTS, load_default=refs.SORTS["best_match"],
                          metadata={"description": "best_match (default) or newest_first"})
    time_range = ChoiceField(refs.WEB_TIME_RANGES,
                             metadata={"description": "only pages from this period: past_day, past_3_months, past_6_months, past_year or past_2_years"})
    site = _site()
    safe_search = Flag(load_default=False, metadata={"description": "true = family search: adult results are left out"})
    autocorrect = Flag(load_default=True, metadata={"description": "false = search the text exactly as typed, without Yandex's spelling fix (default true)"})


class ImagesSearchSchema(BaseSchema):
    query = _query()
    page = PageField(max_page=MAX_IMAGES_PAGE, metadata={"description": f"result page, 30 images each (1 to {MAX_IMAGES_PAGE})"})
    size = ChoiceField(list(refs.IMAGE_SIZES), metadata={"description": "large, medium, small or wallpaper"})
    orientation = ChoiceField(list(refs.IMAGE_ORIENTATIONS), metadata={"description": "horizontal, vertical or square"})
    type = ChoiceField(list(refs.IMAGE_TYPES), metadata={"description": "photo, clipart, lineart, face or demotivator"})
    color = ChoiceField(list(refs.IMAGE_COLORS), metadata={"description": "color (colour pictures only), gray (black and white), red, green, blue, white or black"})
    file_type = ChoiceField(refs.IMAGE_FILE_TYPES, metadata={"description": "jpg, png or gif (animated)"})
    time_range = ChoiceField(refs.IMAGE_TIME_RANGES, metadata={"description": "past_week = only pictures found in the last 7 days"})
    site = _site()


class ImagesReverseSearchSchema(BaseSchema):
    image = ImageField(required=True, metadata={"description": "a direct link of the picture to search by (Yandex downloads it, so it must be public)"})
    page = PageField(max_page=MAX_REVERSE_PAGE, metadata={"description": f"page of the pages holding the picture and of the similar pictures, 40 similar pictures each (1 to {MAX_REVERSE_PAGE})"})


class VideosSearchSchema(BaseSchema):
    query = _query()
    page = PageField(max_page=MAX_VIDEOS_PAGE, metadata={"description": f"result page, 20 videos each (1 to {MAX_VIDEOS_PAGE})"})
    duration = ChoiceField(list(refs.VIDEO_DURATIONS), metadata={"description": "short (under 10 minutes), medium (10 to 65 minutes) or long (over 65 minutes); Yandex's own filter, and medium and long often find only a few videos"})
    time_range = ChoiceField(refs.VIDEO_TIME_RANGES, metadata={"description": "only videos from this period: past_day or past_week"})
    sort_by = ChoiceField(refs.SORTS, load_default=refs.SORTS["best_match"],
                          metadata={"description": "best_match (default) or newest_first"})


class SearchSuggestionsSchema(BaseSchema):
    query = QueryField(max_length=200, metadata={"description": "the text typed so far"})
    limit = LimitField(default=10, max_size=MAX_SUGGESTIONS, metadata={"description": f"how many suggestions (default 10, {MAX_SUGGESTIONS} at most)"})
    region = PositiveInt(metadata={"description": "Yandex region id the suggestions are for (84 United States, 213 Moscow); default 84"})
    language = ChoiceField(list(refs.SUGGESTION_LANGUAGES), load_default="en",
                           metadata={"description": "language of the search box: en (default) or tr (Turkish)"})
