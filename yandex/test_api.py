"""Offline tests for the /yandex/* endpoint functions: the shape of each
answer, the fallback of search, and what a page past the end answers.

    python -m pytest yandex/test_api.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from yandex import api  # noqa: E402
from yandex.fetch import YandexBlocked, YandexNotFound, YandexUpstreamError  # noqa: E402
from yandex.test_parsers import load  # noqa: E402


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(api, "cached_call", lambda namespace, data, fn, ttl: fn(**data))


def test_search_reads_the_report(monkeypatch):
    sent = {}

    def fetch_report(domain, params):
        sent.update(domain=domain, params=params)
        return load("report_coffee.json")

    monkeypatch.setattr(api, "fetch_report", fetch_report)
    answer = api.search("coffee", page=2)
    assert sent == {"domain": "yandex.com", "params": {"text": "coffee", "lr": 84, "p": 1}}
    assert list(answer) == ["search_query", "corrected_query", "domain", "region_id", "sort_by", "results",
                            "knowledge_panel", "images", "videos", "places", "related_searches", "pagination"]
    assert (answer["search_query"], answer["domain"], answer["region_id"], answer["sort_by"]) == (
        "coffee", "yandex.com", 84, "best_match")
    assert answer["results"][0]["rank"] == 11
    assert answer["pagination"] == {"page": 2, "items_per_page": 10, "total_pages": None, "total_count": None,
                                    "has_next": True}


def test_search_regions_follow_the_domain(monkeypatch):
    seen = []
    monkeypatch.setattr(api, "fetch_report", lambda domain, params: seen.append((domain, params.get("lr"))) or load("report_no_result.json"))
    api.search("a", domain="yandex.ru")
    api.search("a", domain="yandex.com.tr")
    api.search("a", domain="yandex.ru", region=2)
    assert seen == [("yandex.ru", 213), ("yandex.com.tr", None), ("yandex.ru", 2)]


def test_search_falls_back_to_the_plain_rows(monkeypatch):
    def refused(domain, params):
        raise YandexBlocked("captcha")

    monkeypatch.setattr(api, "fetch_report", refused)
    monkeypatch.setattr(api, "fetch_jsonproxy", lambda domain, params: load("jsonproxy_coffee.json"))
    answer = api.search("coffee", sort_by="tm")
    assert len(answer["results"]) == 10 and answer["sort_by"] == "newest_first"
    assert answer["knowledge_panel"] is None and answer["images"] == [] and "last_page" not in answer
    assert answer["pagination"]["has_next"] is True
    monkeypatch.setattr(api, "fetch_jsonproxy", lambda domain, params: None)       # past the site's last page
    assert api.search("coffee", page=25)["results"] == []


def test_search_without_results_and_the_last_page(monkeypatch):
    monkeypatch.setattr(api, "fetch_report", lambda domain, params: load("report_no_result.json"))
    answer = api.search("zxqv")
    assert answer["results"] == [] and answer["pagination"]["has_next"] is False
    monkeypatch.setattr(api, "fetch_report", lambda domain, params: load("report_coffee.json"))
    assert api.search("coffee", page=25)["pagination"]["has_next"] is False


def test_images_search(monkeypatch):
    monkeypatch.setattr(api, "fetch_images", lambda *a: load("images_puppy_page_2.html"))
    answer = api.images_search("golden retriever puppy", page=2)
    assert list(answer) == ["search_query", "corrected_query", "images", "pagination"]
    assert [i["rank"] for i in answer["images"]] == list(range(31, 61))
    assert list(answer["images"][0])[:3] == ["rank", "id", "title"]
    assert answer["pagination"]["has_next"] is True and answer["pagination"]["items_per_page"] == 30
    monkeypatch.setattr(api, "fetch_images", lambda *a: None)      # a page far past the end
    assert api.images_search("golden retriever puppy", page=50)["images"] == []


def test_images_reverse_search(monkeypatch):
    monkeypatch.setattr(api, "fetch_reverse", lambda image, page: load("reverse_page_1.html"))
    answer = api.images_reverse_search("https://www.gstatic.com/webp/gallery/1.jpg")
    assert list(answer) == ["image", "yandex_link", "tags", "text", "pages", "similar_images", "other_sizes", "pagination"]
    assert answer["image"] == "https://www.gstatic.com/webp/gallery/1.jpg"
    assert len(answer["pages"]) == 28 and len(answer["similar_images"]) == 40
    monkeypatch.setattr(api, "fetch_reverse", lambda image, page: load("reverse_unreadable.html"))
    with pytest.raises(YandexNotFound, match="could not read a picture"):
        api.images_reverse_search("https://images.pexels.com/photos/312418/pexels-photo-312418.jpeg")
    monkeypatch.setattr(api, "fetch_reverse", lambda image, page: None)
    assert api.images_reverse_search("https://www.gstatic.com/webp/gallery/1.jpg", page=30)["similar_images"] == []


def test_a_page_without_its_data_is_an_upstream_failure(monkeypatch):
    """Not a ValueError, which route_glue answers with HTTP 400 as if the caller's params were wrong."""
    monkeypatch.setattr(api, "fetch_images", lambda *a: '<div data-state="{}">')
    with pytest.raises(YandexUpstreamError, match="no initialState"):
        api.images_search("puppy")
    monkeypatch.setattr(api, "fetch_reverse", lambda image, page: '<div data-state="{}">')
    with pytest.raises(YandexUpstreamError, match="no initialState"):
        api.images_reverse_search("https://www.gstatic.com/webp/gallery/1.jpg")


def test_videos_search(monkeypatch):
    monkeypatch.setattr(api, "fetch_videos", lambda *a: load("videos_coffee_page_2.json"))
    answer = api.videos_search("coffee", page=2)
    assert list(answer) == ["search_query", "corrected_query", "videos", "pagination"]
    assert answer["videos"][0]["rank"] == 21 and answer["pagination"]["has_next"] is True
    monkeypatch.setattr(api, "fetch_videos", lambda *a: None)
    assert api.videos_search("coffee", page=50) == {
        "search_query": "coffee", "corrected_query": None, "videos": [],
        "pagination": {"page": 50, "items_per_page": 20, "total_pages": None, "total_count": None, "has_next": False}}


def test_search_suggestions(monkeypatch):
    sent = []
    monkeypatch.setattr(api, "fetch_suggestions", lambda *a: sent.append(a) or load("suggestions_coffee_ma.json"))
    answer = api.search_suggestions("coffee ma", limit=3)
    assert sent == [("coffee ma", 3, 84, "en")]
    assert answer == {"query": "coffee ma", "suggestions": [
        {"rank": 1, "suggestion": "anomalous coffee machine 2"}, {"rank": 2, "suggestion": "coffee machine game"},
        {"rank": 3, "suggestion": "coffee matte"}]}
