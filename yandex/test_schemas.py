"""Offline tests for the /yandex/* request schemas, the reference
resolvers and the query strings the fetch layer builds.

    python -m pytest yandex/test_schemas.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from yandex import fetch, refs, schemas  # noqa: E402
from schema_fields import load_query  # noqa: E402


def ok(schema, query):
    data, error = load_query(schema, query)
    assert error is None, error
    return data


def bad(schema, query, field):
    data, error = load_query(schema, query)
    assert data is None
    assert field in error["errors"], error
    return error["errors"][field][0]


# ---- refs ----------------------------------------------------------------------------

@pytest.mark.parametrize("value, expected", [
    ("wikipedia.org", "wikipedia.org"),
    (" WWW.Wikipedia.org ", "wikipedia.org"),
    ("en.wikipedia.org", "en.wikipedia.org"),
    ("https://en.wikipedia.org/wiki/Coffee?x=1", "en.wikipedia.org"),
    ("//www.bbc.co.uk/news", "bbc.co.uk"),
    ("pinterest.com/pin/1", "pinterest.com"),
])
def test_resolve_site(value, expected):
    assert refs.resolve_site(value) == expected


@pytest.mark.parametrize("value", ["", "wikipedia", "not a site", "http://", "exa mple.com"])
def test_resolve_site_rejects(value):
    with pytest.raises(ValueError, match="site must be a domain"):
        refs.resolve_site(value)


def test_resolve_image():
    assert refs.resolve_image(" https://www.gstatic.com/webp/gallery/1.jpg ") == "https://www.gstatic.com/webp/gallery/1.jpg"
    assert refs.resolve_image("//example.com/a.png") == "https://example.com/a.png"
    for value in ("", "photo.jpg", "ftp://example.com/a.jpg", "https://localhost/a.jpg", "https://example.com/" + "a" * 2000):
        with pytest.raises(ValueError, match="image"):
            refs.resolve_image(value)


def test_region_for():
    assert refs.region_for("yandex.com", None) == 84
    assert refs.region_for("yandex.ru", None) == 213
    assert refs.region_for("yandex.com.tr", None) is None
    assert refs.region_for("yandex.com", 10393) == 10393


# ---- search --------------------------------------------------------------------------

def test_search_defaults():
    assert ok(schemas.SearchSchema, {"query": "  coffee   beans "}) == {
        "query": "coffee beans", "page": 1, "domain": "yandex.com", "region": None, "sort_by": "", "time_range": None,
        "site": None, "safe_search": False, "autocorrect": True}


def test_search_accepts_every_form():
    data = ok(schemas.SearchSchema, {"query": "coffee", "page": "25", "domain": "YANDEX.RU", "region": "213",
                                     "sort_by": "newest_first", "time_range": "past_year",
                                     "site": "https://en.wikipedia.org/wiki/Coffee", "safe_search": "true",
                                     "autocorrect": "false"})
    assert data == {"query": "coffee", "page": 25, "domain": "yandex.ru", "region": 213, "sort_by": "tm",
                    "time_range": "5", "site": "en.wikipedia.org", "safe_search": True, "autocorrect": False}
    for name, token in refs.WEB_TIME_RANGES.items():
        assert ok(schemas.SearchSchema, {"query": "a", "time_range": name})["time_range"] == token


def test_search_rejects():
    bad(schemas.SearchSchema, {}, "query")
    bad(schemas.SearchSchema, {"query": ""}, "query")
    bad(schemas.SearchSchema, {"query": "a", "page": "26"}, "page")
    bad(schemas.SearchSchema, {"query": "a", "page": "0"}, "page")
    bad(schemas.SearchSchema, {"query": "a", "domain": "yandex.kz"}, "domain")
    bad(schemas.SearchSchema, {"query": "a", "sort_by": "oldest"}, "sort_by")
    bad(schemas.SearchSchema, {"query": "a", "time_range": "past_month"}, "time_range")     # the site answers it with almost nothing
    bad(schemas.SearchSchema, {"query": "a", "region": "usa"}, "region")
    bad(schemas.SearchSchema, {"query": "a", "language": "en"}, "language")     # Yandex ignores it: no such param
    bad(schemas.SearchSchema, {"query": "a", "safe_search": "maybe"}, "safe_search")
    assert "site must be a domain" in bad(schemas.SearchSchema, {"query": "a", "site": "wikipedia"}, "site")
    bad(schemas.SearchSchema, {"query": "a", "text": "b"}, "text")     # an unknown param is not ignored


# ---- images --------------------------------------------------------------------------

def test_images_search():
    assert ok(schemas.ImagesSearchSchema, {"query": "puppy"}) == {
        "query": "puppy", "page": 1, "size": None, "orientation": None, "type": None, "color": None,
        "file_type": None, "time_range": None, "site": None}
    data = ok(schemas.ImagesSearchSchema, {"query": "puppy", "page": "3", "size": "Large", "orientation": "square",
                                           "type": "photo", "color": "red", "file_type": "gif",
                                           "time_range": "past_week", "site": "pinterest.com"})
    assert data == {"query": "puppy", "page": 3, "size": "large", "orientation": "square", "type": "photo",
                    "color": "red", "file_type": "gifan", "time_range": "7D", "site": "pinterest.com"}
    bad(schemas.ImagesSearchSchema, {"query": "puppy", "size": "huge"}, "size")
    bad(schemas.ImagesSearchSchema, {"query": "puppy", "color": "orange"}, "color")
    bad(schemas.ImagesSearchSchema, {"query": "puppy", "file_type": "bmp"}, "file_type")
    bad(schemas.ImagesSearchSchema, {"query": "puppy", "page": "51"}, "page")
    bad(schemas.ImagesSearchSchema, {"page": "1"}, "query")


def test_images_reverse_search():
    assert ok(schemas.ImagesReverseSearchSchema, {"image": "https://www.gstatic.com/webp/gallery/1.jpg"}) == {
        "image": "https://www.gstatic.com/webp/gallery/1.jpg", "page": 1}
    assert ok(schemas.ImagesReverseSearchSchema, {"image": "//example.com/a.png", "page": "30"})["page"] == 30
    bad(schemas.ImagesReverseSearchSchema, {}, "image")
    assert "direct http(s) link" in bad(schemas.ImagesReverseSearchSchema, {"image": "photo.jpg"}, "image")
    bad(schemas.ImagesReverseSearchSchema, {"image": "https://example.com/a.png", "page": "31"}, "page")


# ---- videos --------------------------------------------------------------------------

def test_videos_search():
    assert ok(schemas.VideosSearchSchema, {"query": "coffee"}) == {
        "query": "coffee", "page": 1, "duration": None, "time_range": None, "sort_by": ""}
    data = ok(schemas.VideosSearchSchema, {"query": "coffee", "page": "50", "duration": "long",
                                           "time_range": "past_week", "sort_by": "newest_first"})
    assert data == {"query": "coffee", "page": 50, "duration": "long", "time_range": "9", "sort_by": "tm"}
    bad(schemas.VideosSearchSchema, {"query": "coffee", "duration": "hd"}, "duration")
    bad(schemas.VideosSearchSchema, {"query": "coffee", "time_range": "past_year"}, "time_range")
    bad(schemas.VideosSearchSchema, {"query": "coffee", "page": "51"}, "page")


# ---- suggestions ---------------------------------------------------------------------

def test_search_suggestions():
    assert ok(schemas.SearchSuggestionsSchema, {"query": "coffee ma"}) == {
        "query": "coffee ma", "limit": 10, "region": None, "language": "en"}
    assert ok(schemas.SearchSuggestionsSchema, {"query": "a", "limit": "30", "region": "213", "language": "TR"}) == {
        "query": "a", "limit": 30, "region": 213, "language": "tr"}
    bad(schemas.SearchSuggestionsSchema, {"query": "a", "limit": "31"}, "limit")
    bad(schemas.SearchSuggestionsSchema, {"query": "a", "language": "de"}, "language")
    bad(schemas.SearchSuggestionsSchema, {"query": "a", "language": "ru"}, "language")    # the same list as en
    bad(schemas.SearchSuggestionsSchema, {}, "query")


def test_every_field_is_described():
    for schema in (schemas.SearchSchema, schemas.ImagesSearchSchema, schemas.ImagesReverseSearchSchema,
                   schemas.VideosSearchSchema, schemas.SearchSuggestionsSchema):
        for name, field in schema().fields.items():
            assert field.metadata.get("description"), f"{schema.__name__}.{name}"


# ---- the query strings ---------------------------------------------------------------

def test_web_params():
    assert fetch.web_params("coffee") == {"text": "coffee"}
    assert fetch.web_params("coffee", page=1, region=84) == {"text": "coffee", "lr": 84}
    assert fetch.web_params("coffee", page=3, region=213, sort="tm", time_range="77", site="wikipedia.org",
                            safe_search=True, autocorrect=False) == {
        "text": "coffee", "lr": 213, "p": 2, "how": "tm", "within": "77", "site": "wikipedia.org", "family": "yes",
        "noreask": "1"}
